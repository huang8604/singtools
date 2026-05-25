APK 签名网页工具

功能说明
- 通过网页管理多个项目。
- 每个项目可以上传和管理多组签名密钥：platform.pk8 和 platform.x509.pem。
- 签名页面可以选择项目和密钥，并显示密钥说明。
- 上传待签名 APK 后，系统调用当前目录的 apksigner.jar 生成签名 APK。
- 历史记录中可以下载签名前 APK、签名后 APK，也可以删除单条历史及关联文件。
- 服务监听 0.0.0.0:8000，可在可信局域网内通过 http://本机IP:8000 访问。

安装依赖
1. 确认 Java 可用：
   java -jar ./apksigner.jar --help

2. 安装 Python 依赖：
   python3 -m pip install --user -r requirements.txt

启动服务
   python3 app.py

访问地址
- 本机访问：http://127.0.0.1:8000
- 局域网访问：http://本机IP:8000

数据目录
- data/projects.json：项目和密钥索引。
- data/history.json：签名历史记录。
- data/projects/<项目ID>/readme.txt：项目说明。
- data/projects/<项目ID>/keys/<密钥ID>/platform.pk8：私钥文件。
- data/projects/<项目ID>/keys/<密钥ID>/platform.x509.pem：证书文件。
- data/projects/<项目ID>/keys/<密钥ID>/readme.txt：密钥说明。
- data/projects/<项目ID>/uploads/：签名前 APK。
- data/projects/<项目ID>/signed/：签名后 APK。

现有项目导入
首次启动时，如果 data/projects.json 不存在，程序会扫描当前目录下包含 platform.pk8 和 platform.x509.pem 的一级目录。现有 FT08 目录会被复制导入为一个项目和默认密钥，原 FT08 目录不会被删除或修改。

安全说明
- 本工具面向可信局域网使用，不建议直接暴露到公网。
- 文件上传会限制后缀，下载只允许下载系统登记的历史文件。
- 签名命令使用参数列表调用，不拼接 shell 命令。
