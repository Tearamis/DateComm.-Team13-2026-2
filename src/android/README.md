# UDP Chat for Android

Android 9 이상용 시험 APK다. 기존 Windows UDP Chat 서버 및 중계 검사기와 같은 UDP 프로토콜을 사용한다.

1. APK를 안드로이드 기기로 옮겨 설치한다.
2. Windows에서 최신 UDP_Server.exe를 실행한다.
3. 같은 Wi-Fi에서 안드로이드 앱의 서버 주소에 Windows PC의 LAN IP와 UDP 서버 포트를 넣고 닉네임으로 연결한다. 중계 시험이라면 서버 주소 대신 중계 PC의 LAN IP와 중계 포트를 사용한다. 휴대폰의 127.0.0.1은 휴대폰 자신을 가리킨다.

전체 채팅과 귓속말, 이미지 첨부 및 받은 이미지 저장을 지원한다. 받는 사람은 메시지 입력 위에서 선택한다. 받은 이미지의 애니메이션 WebP는 반복 재생된다. 안드로이드에서 보내는 애니메이션은 첫 프레임만 압축 WebP로 전송한다. 이미지를 길게 누르면 저장할 수 있다.

Windows용 PowerShell 빌드에는 JDK 17, Android SDK Platform 35, Build Tools 35.0.0이 필요하다.
```powershell
pwsh -File build.ps1 -Sdk C:\path\to\Android\Sdk
```
기본 결과는 build/UDP_Chat_Android.apk이며 시험용 키로 서명한다. 인접 버전 업데이트 설치에는 동일한 서명 키를 사용한다. 배포용 키는 별도로 관리한다.

JVM에서 네트워크 코드를 실행해 기존 Python 채팅 서버와 연결, 한글·이모지·따옴표가 포함된 귓속말, 첨부 프레임, 하트비트, 손실 주입 후 재전송을 확인했다. 기기 설치와 Android 이미지 UI는 기기에서 별도 확인해야 한다.
