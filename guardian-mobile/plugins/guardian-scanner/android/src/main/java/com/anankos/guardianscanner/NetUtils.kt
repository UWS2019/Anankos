package com.anankos.guardianscanner

import android.content.Context
import android.net.ConnectivityManager
import android.net.LinkProperties
import android.net.wifi.WifiManager
import android.os.Build
import java.io.IOException
import java.net.InetSocketAddress
import java.net.Socket

/**
 * Shared, Capacitor-independent networking helpers used by both the plugin
 * (foreground scans) and the background WorkManager worker.
 */
object NetUtils {

    val PING_PORTS = intArrayOf(80, 443, 22, 139, 445, 53, 7547, 8080)

    data class NetInfo(val localIp: String, val gateway: String, val cidr: String, val prefix: Int)

    fun getNetworkInfo(context: Context): NetInfo {
        val wifi = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
        val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager

        @Suppress("DEPRECATION")
        val dhcp = wifi.dhcpInfo
        val localIp = intToIp(dhcp?.ipAddress ?: 0)
        var gateway = intToIp(dhcp?.gateway ?: 0)

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            val lp: LinkProperties? = cm.getLinkProperties(cm.activeNetwork)
            lp?.routes?.firstOrNull { it.isDefaultRoute && it.gateway != null }?.let {
                it.gateway?.hostAddress?.let { g -> if (g.contains('.')) gateway = g }
            }
        }
        val base = localIp.substringBeforeLast('.', "")
        val cidr = if (base.isNotEmpty()) "$base.0/24" else ""
        return NetInfo(localIp, gateway, cidr, 24)
    }

    fun subnetBase(context: Context): String {
        val wifi = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
        @Suppress("DEPRECATION")
        val localIp = intToIp(wifi.dhcpInfo?.ipAddress ?: 0)
        return localIp.substringBeforeLast('.', "")
    }

    fun isAlive(ip: String, timeoutMs: Int): Boolean {
        for (p in PING_PORTS) if (tcpOpen(ip, p, timeoutMs)) return true
        return tcpRefused(ip, 9, timeoutMs)
    }

    fun tcpOpen(ip: String, port: Int, timeoutMs: Int): Boolean {
        return try {
            Socket().use { s -> s.connect(InetSocketAddress(ip, port), timeoutMs); true }
        } catch (e: IOException) {
            false
        }
    }

    fun tcpRefused(ip: String, port: Int, timeoutMs: Int): Boolean {
        return try {
            Socket().use { s -> s.connect(InetSocketAddress(ip, port), timeoutMs) }
            false
        } catch (e: java.net.ConnectException) {
            (e.message ?: "").contains("refused", ignoreCase = true)
        } catch (e: IOException) {
            false
        }
    }

    fun intToIp(v: Int): String {
        if (v == 0) return ""
        return "${v and 0xff}.${v shr 8 and 0xff}.${v shr 16 and 0xff}.${v shr 24 and 0xff}"
    }

    fun ipToLong(ip: String): Long {
        return try { ip.split('.').fold(0L) { acc, o -> (acc shl 8) + o.toLong() } } catch (_: Exception) { 0L }
    }

    fun freqToChannel(freq: Int): Int = when {
        freq <= 0 -> 0
        freq == 2484 -> 14
        freq in 2412..2472 -> (freq - 2412) / 5 + 1
        freq in 5170..5825 -> (freq - 5000) / 5
        freq in 5955..7115 -> (freq - 5950) / 5
        else -> 0
    }
}
