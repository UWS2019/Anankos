package com.anankos.guardianscanner

import android.Manifest
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothManager
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.content.Context
import android.net.wifi.WifiManager
import android.os.Build
import com.getcapacitor.JSArray
import com.getcapacitor.JSObject
import com.getcapacitor.Plugin
import com.getcapacitor.PluginCall
import com.getcapacitor.PluginMethod
import com.getcapacitor.annotation.CapacitorPlugin
import com.getcapacitor.annotation.Permission
import com.getcapacitor.annotation.PermissionCallback
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import java.util.concurrent.atomic.AtomicInteger
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll

/**
 * Native scanning for Anankos Guardian.
 *
 *  - getNetworkInfo(): local IPv4, gateway, /24 CIDR
 *  - sweep(): TCP host discovery + port scan across the subnet (coroutines)
 *  - wifiCurrent()/wifiScan(): connected-network security + nearby AP survey
 *  - bleScan(): Bluetooth LE advertisement + bonded-device enumeration
 *
 * Everything is read-only: it connects to detect open ports and listens to the
 * radios. It never transmits payloads, pairs, or joins networks.
 */
@CapacitorPlugin(
    name = "GuardianScanner",
    permissions = [
        Permission(strings = [Manifest.permission.ACCESS_FINE_LOCATION], alias = "location"),
        Permission(strings = [Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT], alias = "bluetooth")
    ]
)
class GuardianScannerPlugin : Plugin() {

    private val scope = CoroutineScope(Dispatchers.IO + Job())

    // Ports used purely to decide "is this host alive?" during discovery.
    private val PING_PORTS = intArrayOf(80, 443, 22, 139, 445, 53, 7547, 8080)

    @PluginMethod
    fun getNetworkInfo(call: PluginCall) {
        try {
            val n = NetUtils.getNetworkInfo(context)
            val res = JSObject()
            res.put("localIp", n.localIp)
            res.put("gateway", n.gateway)
            res.put("cidr", n.cidr)
            res.put("prefix", n.prefix)
            call.resolve(res)
        } catch (e: Exception) {
            call.reject("getNetworkInfo failed: ${e.message}")
        }
    }

    @PluginMethod
    fun mdnsScan(call: PluginCall) {
        val durationMs = call.getInt("durationMs", 5000)!!.toLong()
        scope.launch {
            try {
                val map = MdnsScanner.scan(context, durationMs)
                val services = JSArray()
                map.forEach { (ip, name) ->
                    val o = JSObject(); o.put("ip", ip); o.put("name", name); services.put(o)
                }
                val res = JSObject(); res.put("services", services)
                withContext(Dispatchers.Main) { call.resolve(res) }
            } catch (e: Exception) {
                withContext(Dispatchers.Main) { call.reject("mdnsScan failed: ${e.message}") }
            }
        }
    }

    @PluginMethod
    fun sweep(call: PluginCall) {
        val portsArr = call.getArray("ports") ?: JSArray()
        val ports = ArrayList<Int>()
        for (i in 0 until portsArr.length()) ports.add(portsArr.getInt(i))
        val timeoutMs = call.getInt("timeoutMs", 800)!!
        val concurrency = call.getInt("concurrency", 48)!!

        val base = NetUtils.subnetBase(context)
        if (base.isEmpty()) { call.reject("No Wi-Fi subnet. Connect to Wi-Fi and try again."); return }

        scope.launch {
            try {
                val hosts = (1..254).map { "$base.$it" }
                val sem = Semaphore(concurrency)
                val doneCount = AtomicInteger(0)

                // Phase 1: discovery (is the host alive?)
                val alive = ArrayList<String>()
                val discoveryJobs = hosts.map { ip ->
                    async {
                        sem.withPermit {
                            val up = NetUtils.isAlive(ip, timeoutMs)
                            val d = doneCount.incrementAndGet()
                            emitProgress("discovery", d, hosts.size, ip)
                            if (up) synchronized(alive) { alive.add(ip) }
                        }
                    }
                }
                discoveryJobs.awaitAll()

                // Phase 2: port scan the alive hosts
                val devices = JSArray()
                val sem2 = Semaphore(concurrency)
                val pdone = AtomicInteger(0)
                val portJobs = alive.sortedBy { NetUtils.ipToLong(it) }.map { ip ->
                    async {
                        val open = ArrayList<Int>()
                        val inner = Semaphore(16)
                        ports.map { port ->
                            async {
                                inner.withPermit { if (NetUtils.tcpOpen(ip, port, timeoutMs)) synchronized(open) { open.add(port) } }
                            }
                        }.awaitAll()
                        sem2.withPermit {
                            val pd = pdone.incrementAndGet()
                            emitProgress("ports", pd, alive.size, ip)
                        }
                        val dev = JSObject()
                        dev.put("ip", ip)
                        dev.put("mac", JSObject.NULL)      // ARP is blocked on Android 10+; names come from vendor/mDNS later
                        dev.put("vendor", JSObject.NULL)
                        val op = JSArray(); open.sorted().forEach { op.put(it) }
                        dev.put("openPorts", op)
                        synchronized(devices) { devices.put(dev) }
                    }
                }
                portJobs.awaitAll()

                val res = JSObject()
                res.put("devices", devices)
                withContext(Dispatchers.Main) { call.resolve(res) }
            } catch (e: Exception) {
                withContext(Dispatchers.Main) { call.reject("sweep failed: ${e.message}") }
            }
        }
    }

    @PluginMethod
    fun wifiCurrent(call: PluginCall) {
        try {
            val wifi = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
            @Suppress("DEPRECATION")
            val info = wifi.connectionInfo
            @Suppress("DEPRECATION")
            var ssid = info?.ssid?.replace("\"", "")
            if (ssid == "<unknown ssid>") ssid = null

            // Match the connected BSSID against scan results to read its security.
            var security: String? = null
            try {
                @Suppress("DEPRECATION")
                val results = wifi.scanResults
                @Suppress("DEPRECATION")
                val bssid = info?.bssid
                val match = results?.firstOrNull { it.BSSID == bssid }
                security = match?.capabilities
            } catch (_: SecurityException) { }

            val res = JSObject()
            res.put("ssid", ssid ?: JSObject.NULL)
            res.put("security", security ?: JSObject.NULL)
            call.resolve(res)
        } catch (e: Exception) {
            call.reject("wifiCurrent failed: ${e.message}")
        }
    }

    @PluginMethod
    fun wifiScan(call: PluginCall) {
        if (getPermissionState("location") != com.getcapacitor.PermissionState.GRANTED) {
            requestPermissionForAlias("location", call, "afterPerm")
            return
        }
        doWifiScan(call)
    }

    @PermissionCallback
    private fun afterPerm(call: PluginCall) {
        // Re-dispatch based on which method asked. Both scans re-check perms.
        when (call.methodName) {
            "wifiScan" -> doWifiScan(call)
            "bleScan" -> doBleScan(call)
            else -> call.resolve()
        }
    }

    private fun doWifiScan(call: PluginCall) {
        try {
            val wifi = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
            @Suppress("DEPRECATION")
            wifi.startScan()
            @Suppress("DEPRECATION")
            val results: List<android.net.wifi.ScanResult> = wifi.scanResults ?: emptyList()
            val arr = JSArray()
            for (r in results) {
                val o = JSObject()
                @Suppress("DEPRECATION")
                o.put("ssid", if (r.SSID.isNullOrEmpty()) "(hidden network)" else r.SSID)
                o.put("bssid", r.BSSID ?: JSObject.NULL)
                o.put("security", r.capabilities ?: "")
                o.put("signal", WifiManager.calculateSignalLevel(r.level, 101)) // 0-100
                o.put("channel", NetUtils.freqToChannel(r.frequency))
                arr.put(o)
            }
            val res = JSObject()
            res.put("networks", arr)
            call.resolve(res)
        } catch (e: SecurityException) {
            call.reject("Location permission is required for Wi-Fi scanning.")
        } catch (e: Exception) {
            call.reject("wifiScan failed: ${e.message}")
        }
    }

    @PluginMethod
    fun bleScan(call: PluginCall) {
        val needed = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) "bluetooth" else "location"
        if (getPermissionState(needed) != com.getcapacitor.PermissionState.GRANTED) {
            requestPermissionForAlias(needed, call, "afterPerm")
            return
        }
        doBleScan(call)
    }

    private fun doBleScan(call: PluginCall) {
        val durationMs = call.getInt("durationMs", 6000)!!.toLong()
        try {
            val btm = context.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager
            val adapter: BluetoothAdapter? = btm?.adapter
            if (adapter == null) {
                val res = JSObject(); res.put("available", false); res.put("devices", JSArray()); call.resolve(res); return
            }
            val powered = adapter.isEnabled
            val discoverable = adapter.scanMode == BluetoothAdapter.SCAN_MODE_CONNECTABLE_DISCOVERABLE
            val found = LinkedHashMap<String, JSObject>()

            // Bonded (paired) devices first.
            try {
                adapter.bondedDevices?.forEach { dev ->
                    val o = JSObject()
                    o.put("name", dev.name ?: "Unknown device")
                    o.put("address", dev.address)
                    o.put("connected", false)
                    o.put("paired", true)
                    found[dev.address] = o
                }
            } catch (_: SecurityException) { }

            if (!powered) {
                val res = JSObject()
                res.put("available", true); res.put("powered", false); res.put("discoverable", discoverable)
                val arr = JSArray(); found.values.forEach { arr.put(it) }; res.put("devices", arr)
                call.resolve(res); return
            }

            val scanner = adapter.bluetoothLeScanner
            if (scanner == null) {
                val res = JSObject(); res.put("available", true); res.put("powered", true); res.put("discoverable", discoverable)
                val arr = JSArray(); found.values.forEach { arr.put(it) }; res.put("devices", arr)
                call.resolve(res); return
            }

            val cb = object : ScanCallback() {
                override fun onScanResult(callbackType: Int, result: ScanResult) {
                    try {
                        val dev = result.device
                        val addr = dev.address ?: return
                        val name = result.scanRecord?.deviceName ?: dev.name
                        val existing = found[addr]
                        if (existing == null) {
                            val o = JSObject()
                            o.put("name", name ?: "Unknown device")
                            o.put("address", addr)
                            o.put("connected", false)
                            o.put("paired", false)
                            o.put("rssi", result.rssi)
                            found[addr] = o
                        } else {
                            existing.put("rssi", result.rssi)
                            if (!name.isNullOrEmpty()) existing.put("name", name)
                        }
                    } catch (_: SecurityException) { }
                }
            }

            try {
                scanner.startScan(cb)
            } catch (e: SecurityException) {
                call.reject("Bluetooth scan permission is required.")
                return
            }

            scope.launch {
                kotlinx.coroutines.delay(durationMs)
                try { scanner.stopScan(cb) } catch (_: Exception) { }
                val res = JSObject()
                res.put("available", true)
                res.put("powered", true)
                res.put("discoverable", discoverable)
                val arr = JSArray(); found.values.forEach { arr.put(it) }
                res.put("devices", arr)
                withContext(Dispatchers.Main) { call.resolve(res) }
            }
        } catch (e: Exception) {
            call.reject("bleScan failed: ${e.message}")
        }
    }

    @PluginMethod
    fun requestPermissions(call: PluginCall) {
        // Delegates to Capacitor's permission flow for all declared aliases.
        super.requestPermissions(call)
    }

    // ---------------- background schedule (WorkManager) ----------------

    private val UNIQUE_WORK = "guardian-periodic-scan"

    @PluginMethod
    fun scheduleStart(call: PluginCall) {
        try {
            var minutes = call.getInt("intervalMinutes", 60)!!.toLong()
            if (minutes < 15) minutes = 15 // Android's minimum periodic interval
            val req = androidx.work.PeriodicWorkRequestBuilder<GuardianWorker>(
                minutes, java.util.concurrent.TimeUnit.MINUTES
            ).addTag(UNIQUE_WORK).build()
            androidx.work.WorkManager.getInstance(context).enqueueUniquePeriodicWork(
                UNIQUE_WORK,
                androidx.work.ExistingPeriodicWorkPolicy.UPDATE,
                req
            )
            if (call.getBoolean("runOnStart", false)!!) enqueueOneShot()
            val res = JSObject()
            res.put("enabled", true); res.put("intervalMinutes", minutes)
            res.put("lastRunAt", lastRunAt())
            call.resolve(res)
        } catch (e: Exception) {
            call.reject("scheduleStart failed: ${e.message}")
        }
    }

    @PluginMethod
    fun scheduleStop(call: PluginCall) {
        try {
            androidx.work.WorkManager.getInstance(context).cancelUniqueWork(UNIQUE_WORK)
            val res = JSObject(); res.put("enabled", false); res.put("lastRunAt", lastRunAt())
            call.resolve(res)
        } catch (e: Exception) { call.reject("scheduleStop failed: ${e.message}") }
    }

    @PluginMethod
    fun scheduleRunNow(call: PluginCall) {
        try {
            enqueueOneShot()
            val res = JSObject(); res.put("enabled", isScheduled()); res.put("lastRunAt", lastRunAt())
            call.resolve(res)
        } catch (e: Exception) { call.reject("scheduleRunNow failed: ${e.message}") }
    }

    @PluginMethod
    fun scheduleStatus(call: PluginCall) {
        try {
            val res = JSObject()
            res.put("enabled", isScheduled())
            res.put("lastRunAt", lastRunAt())
            call.resolve(res)
        } catch (e: Exception) { call.reject("scheduleStatus failed: ${e.message}") }
    }

    private fun enqueueOneShot() {
        val one = androidx.work.OneTimeWorkRequestBuilder<GuardianWorker>().build()
        androidx.work.WorkManager.getInstance(context).enqueue(one)
    }

    private fun isScheduled(): Boolean {
        return try {
            val infos = androidx.work.WorkManager.getInstance(context)
                .getWorkInfosForUniqueWork(UNIQUE_WORK).get()
            infos.any { it.state == androidx.work.WorkInfo.State.ENQUEUED || it.state == androidx.work.WorkInfo.State.RUNNING }
        } catch (_: Exception) { false }
    }

    private fun lastRunAt(): Long {
        return context.getSharedPreferences(GuardianWorker.PREFS, Context.MODE_PRIVATE)
            .getLong(GuardianWorker.KEY_LAST_RUN, 0L)
    }

    // ---------------- helpers ----------------

    private fun emitProgress(phase: String, done: Int, total: Int, current: String) {
        val o = JSObject()
        o.put("phase", phase); o.put("done", done); o.put("total", total); o.put("current", current)
        notifyListeners("sweepProgress", o)
    }
}
