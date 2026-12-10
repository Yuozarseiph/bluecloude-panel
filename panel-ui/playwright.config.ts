import {defineConfig} from '@playwright/test';
export default defineConfig({testDir:'./e2e',use:{baseURL:process.env.PANEL_E2E_URL||'https://127.0.0.1:8443',ignoreHTTPSErrors:true},reporter:'list'});
