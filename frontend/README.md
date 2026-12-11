# URL 转播客前端

基于 React、TypeScript、Vite、Tailwind CSS 与 shadcn/ui 的前端界面。配色沿用 `../docs/design.md` 的北欧色板，界面做成一台拟物的北欧收音机：白蜡木箱体、冲孔网罩、暖光刻度窗、金属旋钮与琴键按钮。

## 一键启动

在项目根目录的 `.env` 已配置完成后，在本目录执行：

```powershell
npm install
npm run start
```

该命令会同时启动：

- 后端：http://127.0.0.1:8000
- 前端：http://127.0.0.1:5173

浏览器打开前端地址即可使用。按 `Ctrl+C` 会同时停止前后端。

## 只启动前端

如果后端已经自行启动：

```powershell
npm run dev
```

开发服务器会把 `/api` 请求代理到后端 `http://127.0.0.1:8000`，因此浏览器端无需配置 CORS。

## 构建与检查

```powershell
npm run build
npm run lint
```

## 环境变量

可选创建 `frontend/.env.local`：

```dotenv
VITE_API_BASE_URL=/api
```

如果需要连接另一台机器上的后端，可填写完整地址，例如：

```dotenv
VITE_API_BASE_URL=http://192.168.1.10:8000
```

此时后端需要配置相应的 CORS 允许规则。

## 页面功能

整台收音机分三块面板，全部放在同一个箱体里：

- 左仓：扬声器网罩（中间的圆窗是封面唱片，播放时旋转）与播客列表（预设台，显示文章标题和状态指示灯，可逐期删除）；
- 中仓：播客主体。信号灯、刻度窗（播放进度，可点可拖）、TUNE 旋钮与走带键（换台）、VOL 旋钮（音量，记忆上次音量），下方显示窗用波段键切换对话稿、补充资料与任务信息；
- 右仓：生成播客。输入地址、选择两种音色、扩展讨论开关与录制键。

另外：

- 表单校验和提交错误提示；
- 自动轮询任务状态，刷新页面后可通过本地存储恢复当前任务；
- 旋钮支持拖动、滚轮和方向键；
- 封面与部分 TTS 失败的降级说明；
- 键盘焦点、加载、空内容和响应式布局（窄屏时三块面板在箱体内上下叠放）。

## 目录结构

```text
src/
├── components/
│   ├── ui/                 shadcn/ui 组件
│   ├── Knob.tsx            拟物旋钮（拖动、滚轮、方向键）
│   ├── RadioControls.tsx   信号灯、刻度窗、走带键与旋钮
│   ├── Transcript.tsx      逐句文稿，随播放高亮并可点击跳转
│   ├── TaskForm.tsx        任务提交表单
│   ├── TaskHistory.tsx     播客列表（预设台）
│   ├── TaskProgress.tsx    等待与失败状态
│   └── TaskResult.tsx      文稿、补充资料与任务详情
├── lib/
│   ├── api.ts              后端接口封装
│   ├── types.ts            API 类型定义
│   ├── useRadio.ts         音频元素状态，供唱盘视窗与走带键共用
│   └── voices.ts           可选音色
├── App.tsx                 箱体布局、状态轮询与音频
└── index.css               拟物材质（木材、网罩、金属、暖光窗）与布局
```
