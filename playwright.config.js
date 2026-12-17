import {defineConfig} from '@playwright/test'
import {mkdtempSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'

const port = Number(process.env.STUDIO_E2E_PORT || 8011)
if (!Number.isInteger(port) || port < 1 || port > 65535) {
 throw new Error('STUDIO_E2E_PORT must be a port between 1 and 65535')
}
const baseURL = 'http://127.0.0.1:'+port

export default defineConfig({
 testDir:'tests',
 workers:1,
 use:{
  browserName:'chromium',
  baseURL,
  launchOptions:process.env.STUDIO_E2E_CHROMIUM?{executablePath:process.env.STUDIO_E2E_CHROMIUM}:undefined
 },
 webServer:{
  command:(process.env.STUDIO_PYTHON || 'python')+' -m uvicorn studio.api:app --host 127.0.0.1 --port '+port,
  url:baseURL+'/api/system',
  timeout:30_000,
  env:{STUDIO_ROOT:mkdtempSync(join(tmpdir(),'studio-e2e-')),ALLOW_FLOW:'0',STUDIO_PORT:String(port),PYTHONUTF8:'1'}
 }
})
