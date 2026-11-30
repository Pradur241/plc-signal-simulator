'use strict';

const { contextBridge } = require('electron');

contextBridge.exposeInMainWorld('signalForgeDesktop', {
  platform: process.platform,
  appName: 'Signal Forge'
});
