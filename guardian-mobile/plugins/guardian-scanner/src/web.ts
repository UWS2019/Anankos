import { WebPlugin } from '@capacitor/core';

import type {
  GuardianScannerPlugin,
  NetworkInfoResult,
  SweepResult,
  WifiCurrentResult,
  WifiScanResult,
  BleScanResult,
} from './definitions';

/**
 * Web stub. A browser cannot raw-socket scan or read Wi-Fi/Bluetooth, so this
 * returns empty/neutral data. The real work is in the Android implementation;
 * the app's bridge.js also carries its own demo-data fallback for previews.
 */
export class GuardianScannerWeb extends WebPlugin implements GuardianScannerPlugin {
  async getNetworkInfo(): Promise<NetworkInfoResult> {
    return { localIp: '', gateway: '', cidr: '', prefix: 24 };
  }
  async sweep(): Promise<SweepResult> {
    return { devices: [] };
  }
  async wifiCurrent(): Promise<WifiCurrentResult> {
    return { ssid: null, security: null };
  }
  async wifiScan(): Promise<WifiScanResult> {
    return { networks: [] };
  }
  async bleScan(): Promise<BleScanResult> {
    return { available: false, powered: null, discoverable: null, devices: [] };
  }
  async requestPermissions(): Promise<{ granted: boolean }> {
    return { granted: false };
  }
}
