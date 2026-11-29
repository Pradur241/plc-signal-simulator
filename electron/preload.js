'use strict';

const { contextBridge } = require('electron');

contextBridge.exposeInMainWorld('s7simDesktop', {
  platform: process.platform,
  appName: 'S7 Signal Simulator'
});
