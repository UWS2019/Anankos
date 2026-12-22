import { registerPlugin } from '@capacitor/core';

import type { GuardianScannerPlugin } from './definitions';

const GuardianScanner = registerPlugin<GuardianScannerPlugin>('GuardianScanner', {
  web: () => import('./web').then((m) => new m.GuardianScannerWeb()),
});

export * from './definitions';
export { GuardianScanner };
