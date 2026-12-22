package com.anankos.guardianscanner

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withTimeoutOrNull
import java.util.concurrent.ConcurrentHashMap
import kotlin.coroutines.resume

/**
 * mDNS / Bonjour / DNS-SD discovery. Android 10+ blocks the ARP table, so we
 * recover friendly device names this way instead: we browse the common service
 * types home gadgets advertise (AirPlay, Chromecast, printers, SMB, SSH, HomeKit,
 * etc.) and map each resolved IP to its advertised instance name.
 *
 * Returns ip -> friendly name. Best-effort: NsdManager is finicky and resolves
 * are serialized; tune durationMs / TYPES on-device as needed.
 */
object MdnsScanner {

    private val TYPES = listOf(
        "_airplay._tcp.", "_raop._tcp.", "_googlecast._tcp.", "_spotify-connect._tcp.",
        "_hap._tcp.", "_homekit._tcp.", "_printer._tcp.", "_ipp._tcp.", "_ipps._tcp.",
        "_http._tcp.", "_ssh._tcp.", "_smb._tcp.", "_afpovertcp._tcp.",
        "_workstation._tcp.", "_companion-link._tcp.", "_device-info._tcp.",
        "_amzn-wplay._tcp.", "_googlezone._tcp.", "_nvstream._tcp."
    )

    suspend fun scan(context: Context, durationMs: Long): Map<String, String> {
        val nsd = context.getSystemService(Context.NSD_SERVICE) as? NsdManager ?: return emptyMap()
        val results = ConcurrentHashMap<String, String>()
        val found = Channel<NsdServiceInfo>(Channel.UNLIMITED)
        val resolveMutex = Mutex()
        val listeners = ArrayList<NsdManager.DiscoveryListener>()

        withTimeoutOrNull(durationMs + 500) {
            coroutineScope {
                // Consumer: resolve discovered services one at a time (NsdManager limitation).
                val consumer = launch {
                    for (info in found) {
                        resolveMutex.withLock { resolveOne(nsd, info, results) }
                    }
                }

                // Start a browse per service type.
                for (type in TYPES) {
                    val listener = object : NsdManager.DiscoveryListener {
                        override fun onDiscoveryStarted(serviceType: String?) {}
                        override fun onDiscoveryStopped(serviceType: String?) {}
                        override fun onStartDiscoveryFailed(serviceType: String?, errorCode: Int) {}
                        override fun onStopDiscoveryFailed(serviceType: String?, errorCode: Int) {}
                        override fun onServiceLost(serviceInfo: NsdServiceInfo?) {}
                        override fun onServiceFound(serviceInfo: NsdServiceInfo?) {
                            if (serviceInfo != null) found.trySend(serviceInfo)
                        }
                    }
                    try {
                        nsd.discoverServices(type, NsdManager.PROTOCOL_DNS_SD, listener)
                        listeners.add(listener)
                    } catch (_: Exception) { }
                }

                delay(durationMs)
                found.close()
                consumer.join()
            }
        }

        listeners.forEach { try { nsd.stopServiceDiscovery(it) } catch (_: Exception) { } }
        return results
    }

    private suspend fun resolveOne(
        nsd: NsdManager,
        info: NsdServiceInfo,
        out: ConcurrentHashMap<String, String>
    ) {
        withTimeoutOrNull(1800) {
            suspendCancellableCoroutine<Unit> { cont ->
                val cb = object : NsdManager.ResolveListener {
                    override fun onResolveFailed(serviceInfo: NsdServiceInfo?, errorCode: Int) {
                        if (cont.isActive) cont.resume(Unit)
                    }
                    override fun onServiceResolved(serviceInfo: NsdServiceInfo?) {
                        try {
                            val ip = serviceInfo?.host?.hostAddress
                            val name = cleanName(serviceInfo?.serviceName)
                            if (!ip.isNullOrEmpty() && ip.contains('.') && !name.isNullOrEmpty()) {
                                // Prefer a human-looking name; don't overwrite a good one with a generic.
                                val existing = out[ip]
                                if (existing == null || looksGeneric(existing)) out[ip] = name
                            }
                        } catch (_: Exception) { }
                        if (cont.isActive) cont.resume(Unit)
                    }
                }
                try { nsd.resolveService(info, cb) } catch (_: Exception) { if (cont.isActive) cont.resume(Unit) }
            }
        }
    }

    private fun cleanName(raw: String?): String? {
        if (raw.isNullOrBlank()) return null
        var n = raw.trim()
        // Bonjour escapes spaces as "\032" etc.
        n = n.replace("\\032", " ").replace("\\.", ".")
        n = n.substringBeforeLast("._").trim()
        return if (n.isBlank()) null else n
    }

    private fun looksGeneric(name: String): Boolean {
        val n = name.lowercase()
        return n.startsWith("_") || n == "http" || n == "ipp" || n == "printer"
    }
}
