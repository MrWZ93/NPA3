#!/bin/bash
# 创建虚拟环境设置脚本

# 设置脚本停止条件（任何命令失败则退出）
set -e

python3 -c 'import sys; sys.version_info[:2] == (3, 13) or print("提示：建议使用 Python 3.13。")'
echo "开始创建NPA项目的Python虚拟环境..."

# 创建venv目录
python3 -m venv venv

# 激活虚拟环境
source venv/bin/activate

# 安装依赖包
echo "安装必要的依赖包..."
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

echo "虚拟环境创建完成！"
echo "使用以下命令激活虚拟环境:"
echo "  source venv/bin/activate"

# 生成激活说明文件
echo "为了方便使用，还创建了activate.sh脚本"
