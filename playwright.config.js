import {defineConfig} from '@playwright/test'
import {mkdtempSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'

export default defineConfig({
 testDir:'tests',
 workers:1,
 use:{browserName:'chromium'},
 webServer:{
  command:(process.env.STUDIO_PYTHON || 'python')+' -m uvicorn studio.api:app --host 127.0.0.1 --port 8000',
  url:'http://127.0.0.1:8000/api/system',
  timeout:30_000,
  env:{STUDIO_ROOT:mkdtempSync(join(tmpdir(),'studio-e2e-')),ALLOW_FLOW:'0',PYTHONUTF8:'1'}
 }
})
