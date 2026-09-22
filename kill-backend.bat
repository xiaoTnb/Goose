@echo off
echo 正在关闭所有运行在端口 8000 的进程...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8000.*LISTENING"') do (
    echo 终止进程 ID: %%a
    taskkill /F /PID %%a
)
echo 完成！
pause
