@echo off
python -c "import sys; sys.version_info[:2] == (3, 13) or print('Python 3.13 is recommended.')"
echo 开始创建NPA项目的Python虚拟环境...

REM 创建venv目录
python -m venv venv || exit /b 1

REM 激活虚拟环境
call venv\Scripts\activate.bat || exit /b 1

REM 安装依赖包
echo 安装必要的依赖包...
python -m pip install --upgrade pip || exit /b 1
python -m pip install -r requirements.txt || exit /b 1

echo 虚拟环境创建完成！
echo 使用activate.bat激活虚拟环境
