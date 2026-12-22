import { WebPlugin } from '@capacitor/core';

import type {
  GuardianScannerPlugin,
  NetworkInfoResult,
  SweepResult,
  MdnsScanResult,
  WifiCurrentResult,
  WifiScanResult,
  BleScanResult,
  ScheduleStatus,
  PermissionStates,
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
  async mdnsScan(): Promise<MdnsScanResult> {
    return { services: [] };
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
  async scheduleStart(): Promise<ScheduleStatus> {
    return { enabled: false };
  }
  async scheduleStop(): Promise<ScheduleStatus> {
    return { enabled: false };
  }
  async scheduleStatus(): Promise<ScheduleStatus> {
    return { enabled: false };
  }
  async scheduleRunNow(): Promise<ScheduleStatus> {
    return { enabled: false };
  }
  async checkPermissions(): Promise<PermissionStates> {
    return { location: 'prompt', bluetooth: 'prompt' };
  }
  async requestPermissions(): Promise<PermissionStates> {
    return { location: 'denied', bluetooth: 'denied' };
  }
}
