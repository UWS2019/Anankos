package com.anankos.guardianscanner

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext

/**
 * Runs a quick, low-footprint subnet sweep in the background and raises a
 * notification when something changes that's worth a glance — a device that
 * wasn't on the network last time, or a device exposing a high-risk service
 * (Telnet, RDP, VNC, open ADB, SMB). The full score and findings are still
 * computed in-app (by the JS rules engine) when the user next opens Guardian;
 * this worker only decides whether to nudge them.
 */
class GuardianWorker(appContext: Context, params: WorkerParameters) :
    CoroutineWorker(appContext, params) {

    companion object {
        const val CHANNEL_ID = "guardian_scans"
        const val PREFS = "guardian_scan"
        const val KEY_LAST_IPS = "last_ips"
        const val KEY_LAST_RUN = "last_run"
        // Ports that, if open and reachable from the LAN, warrant a heads-up.
        private val RISKY_PORTS = linkedMapOf(
            23 to "Telnet", 2323 to "Telnet", 3389 to "Remote Desktop",
            5900 to "VNC screen sharing", 5555 to "open ADB debugging", 445 to "Windows file sharing"
        )
        private const val TIMEOUT_MS = 600
    }

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        try {
            val base = NetUtils.subnetBase(applicationContext)
            if (base.isEmpty()) return@withContext Result.success() // not on Wi-Fi; try next cycle

            val hosts = (1..254).map { "$base.$it" }
            val sem = Semaphore(40)
            val alive = java.util.Collections.synchronizedList(ArrayList<String>())
            val risky = java.util.Collections.synchronizedList(ArrayList<Pair<String, String>>())

            hosts.map { ip ->
                async {
                    sem.withPermit {
                        if (NetUtils.isAlive(ip, TIMEOUT_MS)) {
                            alive.add(ip)
                            for ((port, label) in RISKY_PORTS) {
                                if (NetUtils.tcpOpen(ip, port, TIMEOUT_MS)) { risky.add(ip to label); break }
                            }
                        }
                    }
                }
            }.awaitAll()

            val prefs = applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            val previous = prefs.getStringSet(KEY_LAST_IPS, emptySet()) ?: emptySet()
            val current = alive.toSet()
            val newDevices = if (previous.isEmpty()) emptySet() else current - previous

            prefs.edit()
                .putStringSet(KEY_LAST_IPS, current)
                .putLong(KEY_LAST_RUN, System.currentTimeMillis())
                .apply()

            val lines = ArrayList<String>()
            if (risky.isNotEmpty()) {
                val r = risky.first()
                lines.add("${risky.size} device(s) exposing risky services (e.g. ${r.first} — ${r.second})")
            }
            if (newDevices.isNotEmpty()) {
                lines.add("${newDevices.size} new device(s) joined your network")
            }

            if (lines.isNotEmpty()) {
                notify(
                    title = if (risky.isNotEmpty()) "Guardian spotted a risk" else "New device on your network",
                    body = lines.joinToString(" · ") + ". Open Guardian for details."
                )
            }
            Result.success()
        } catch (e: Exception) {
            Result.success() // never hard-fail a background cycle
        }
    }

    private fun notify(title: String, body: String) {
        val ctx = applicationContext
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (ContextCompat.checkSelfPermission(ctx, android.Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) return
        }
        val mgr = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val ch = NotificationChannel(CHANNEL_ID, "Network re-scans", NotificationManager.IMPORTANCE_DEFAULT)
            ch.description = "Alerts from Guardian's background network checks"
            mgr.createNotificationChannel(ch)
        }

        val launch: Intent? = ctx.packageManager.getLaunchIntentForPackage(ctx.packageName)
        val flags = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M)
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        else PendingIntent.FLAG_UPDATE_CURRENT
        val pi = if (launch != null) PendingIntent.getActivity(ctx, 0, launch, flags) else null

        val icon = ctx.applicationInfo.icon
        val n = NotificationCompat.Builder(ctx, CHANNEL_ID)
            .setSmallIcon(if (icon != 0) icon else android.R.drawable.ic_dialog_info)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setAutoCancel(true)
            .setPriority(NotificationCompat.PRIORITY_DEFAULT)
            .apply { if (pi != null) setContentIntent(pi) }
            .build()

        try { NotificationManagerCompat.from(ctx).notify(1001, n) } catch (_: SecurityException) { }
    }
}
