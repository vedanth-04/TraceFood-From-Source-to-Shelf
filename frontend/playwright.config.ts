import { defineConfig } from '@playwright/test';
export default defineConfig({
  testDir:'./tests', fullyParallel:false, workers:1, timeout:45000,
  expect:{timeout:10000}, reporter:'list',
  use:{baseURL:'http://127.0.0.1:5174',viewport:{width:1366,height:768},trace:'retain-on-failure'},
  webServer:[
    {command:'..\\.venv\\Scripts\\python.exe -m uvicorn app.db.serve_browser:app --host 127.0.0.1 --port 8002',cwd:'../backend',url:'http://127.0.0.1:8002/api/health',reuseExistingServer:false,timeout:30000},
    {command:'npm run dev -- --port 5174',url:'http://127.0.0.1:5174',env:{TRACEFOOD_API_TARGET:'http://127.0.0.1:8002'},reuseExistingServer:false,timeout:30000},
  ],
});
