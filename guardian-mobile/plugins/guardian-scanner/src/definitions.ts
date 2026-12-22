import type { PluginListenerHandle } from '@capacitor/core';

export interface NetworkInfoResult {
  localIp: string;
  gateway: string;
  cidr: string;
  prefix: number;
}

export interface SweepOptions {
  /** Port numbers to test on each alive host. */
  ports: number[];
  /** Per-connection timeout in milliseconds (default 800). */
  timeoutMs?: number;
  /** Max simultaneous socket connects (default 48). */
  concurrency?: number;
}

export interface DeviceResult {
  ip: string;
  mac?: string | null;
  vendor?: string | null;
  openPorts: number[];
}

export interface SweepResult {
  devices: DeviceResult[];
}

export interface SweepProgress {
  phase: 'discovery' | 'ports';
  done: number;
  total: number;
  current?: string;
}

export interface WifiCurrentResult {
  ssid: string | null;
  /** Raw security/capabilities string, classified in JS. */
  security: string | null;
}

export interface WifiNetwork {
  ssid: string;
  bssid: string | null;
  security: string;
  signal: number | null; // 0-100
  channel: number | null;
}

export interface WifiScanResult {
  networks: WifiNetwork[];
}

export interface BleScanOptions {
  /** How long to listen for advertisements, in ms (default 6000). */
  durationMs?: number;
}

export interface BleDevice {
  name: string | null;
  address: string | null;
  connected: boolean;
  paired?: boolean;
  rssi?: number | null;
}

export interface BleScanResult {
  available: boolean;
  powered: boolean | null;
  discoverable: boolean | null;
  devices: BleDevice[];
}

export interface GuardianScannerPlugin {
  /** Local IPv4, gateway, and /24 CIDR of the Wi-Fi the phone is on. */
  getNetworkInfo(): Promise<NetworkInfoResult>;

  /** Discover alive hosts on the subnet and scan the given ports. Emits 'sweepProgress'. */
  sweep(options: SweepOptions): Promise<SweepResult>;

  /** Security of the Wi-Fi this device is currently joined to. */
  wifiCurrent(): Promise<WifiCurrentResult>;

  /** Survey the surrounding Wi-Fi access points (requires location permission). */
  wifiScan(): Promise<WifiScanResult>;

  /** Scan for nearby/paired Bluetooth LE devices (requires BLUETOOTH_SCAN / location). */
  bleScan(options: BleScanOptions): Promise<BleScanResult>;

  /** Ask for the runtime permissions the scans need. */
  requestPermissions(): Promise<{ granted: boolean }>;

  addListener(
    eventName: 'sweepProgress',
    listenerFunc: (progress: SweepProgress) => void,
  ): Promise<PluginListenerHandle>;

  removeAllListeners(): Promise<void>;
}
