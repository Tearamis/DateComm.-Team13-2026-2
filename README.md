# Reliable UDP Chat

![Python](https://img.shields.io/badge/Python-3.10%2B-blue)
![Protocol](https://img.shields.io/badge/Protocol-UDP-purple)
![Platform](https://img.shields.io/badge/Platform-Windows-blue)
![Release](https://img.shields.io/github/v/release/Tearamis/DateComm.-Team13-2026-2)
![Tests](https://github.com/Tearamis/DateComm.-Team13-2026-2/actions/workflows/tests.yml/badge.svg)

## 프로젝트 소개

동의대학교 컴퓨터공학과 2026학년도 2학기
데이터통신 13조 팀 프로젝트.

UDP 소켓 위에 자체 신뢰성 전송 프로토콜을 구현하고,
다중 클라이언트 채팅 프로그램과 UDP 중계 검사기를 통해
데이터 전송 및 오류 복구 과정을 확인한다.

## 최종 사용법

### Windows 실행본

Windows 채팅 ZIP을 통째로 풀고 `UDP_Server.exe`를 실행한 뒤 `UDP_Chat.exe`를 두 번 연다. ZIP에 포함된 `_internal` 폴더를 실행 파일과 함께 둔다. 중계 검사기를 사용할 때는 검사기 ZIP도 통째로 풀고 `UDP_Relay_Inspector.exe`를 실행한다.

### Python 소스 실행

Python 3.10 이상과 Tkinter가 필요하다. 저장소 루트에서 PowerShell을 열고 `python -m tkinter`로 Tkinter 창이 열리는지 확인한다. 창을 닫고 아래 명령을 실행한다.

```powershell
cd src/chat
python -m pip install -r requirements.txt
python server.py --host 127.0.0.1 --port 5000
```

저장소 루트에서 PowerShell 창을 두 개 더 열고 각각 실행한다.

```powershell
cd src/chat
python chat_gui.py
```

두 GUI에서 서버 주소 `127.0.0.1`, UDP 포트 `5000`과 서로 다른 닉네임을 사용해 연결한다. 받는 사람을 선택해 문자를 보낸 뒤 상대 창에서 확인한다. 귓속말을 검증하려면 클라이언트 C를 추가하고 A→B 메시지가 C에는 표시되지 않는지 확인한다. 이미지 첨부는 PNG, JPEG, GIF, WebP를 지원하며 원본 한도는 30MB, 전송용 WebP 한도는 512KiB다. 콘솔 클라이언트와 상세 옵션은 [채팅 프로그램 문서](src/chat/README.md)를 참고한다.

### 중계 검사기 연결

소스로 실행할 경우 저장소 루트에서 새 PowerShell 창을 열고 아래 명령을 실행한다.

```powershell
cd src/relay
python inspector.py
```

1. 검사기의 전달 목적지를 서버 주소 `127.0.0.1:5000`으로 설정한다. 중계 수신 주소에는 별도 포트(예: `127.0.0.1:5001`)를 사용한다. 실행본에서 서버 포트를 변경했다면 실제 포트를 사용한다.
2. 장애값을 0으로 두고 중계를 시작한다. 관측할 채팅 앱에서 연결을 해제한 뒤 목적지를 중계 주소와 포트로 바꿔 다시 연결한다.
3. 문자 한 건을 보내 CHAT, 대응 ACK 및 상대 앱 표시를 확인한다. 접속 직후에는 SYN, SYN_ACK, ACK와 서버 등록 흐름도 확인할 수 있다. 이후 방향과 패킷 종류를 선택하고 **장애 설정 적용**을 누른다. 자세한 조작은 [중계 검사기 문서](src/relay/README.md)를 참고한다.

### 시연 순서

한 번에 하나의 장애 조건만 적용한다. 각 시험이 끝나면 장애 설정을 해제하고 다음 시험을 시작한다.

| 시험 | 재현 및 관찰 |
| --- | --- |
| CHAT 또는 ACK 손실 | 채팅이 지나가는 한 방향에서 CHAT 또는 그 반대 방향의 ACK에 일시적으로 손실을 적용한다. 동일 구간에서 같은 SEQ가 재전송되고 해당 ACK가 돌아오는지 확인한다. 수신 화면에는 메시지가 한 번 표시되어야 한다. |
| 역순 도착 | 같은 구간의 연속된 두 CHAT 중 앞 패킷을 늦춰 뒤 패킷이 먼저 도착하게 한다. 검사기의 역순 도착 기록과 수신 화면의 원래 표시 순서를 비교한다. |
| 중복 및 손상 | CHAT에 중복을 적용해 화면에 한 번 표시되는지 확인한다. 손상 시험에서는 유효한 데이터가 재전송된 뒤 표시되는지 확인한다. |
| 정상 종료 | 전송 직후 GUI에서 연결 종료를 요청한다. 대기분 처리 뒤 FIN과 FIN_ACK가 기록되는지 확인한다. |
| 무응답 정리 | 클라이언트를 강제 종료해 FIN 없는 단절을 만든다. 마지막 유효 Heartbeat 응답 이후 기본 약 60초에 서버가 세션을 정리하는지 확인한다. |

ACK는 해당 전송 구간의 수신 확인이다. 최종 화면 도착 여부는 수신 앱에서 확인한다.

### 종료 및 문제 해결

- GUI에서 연결을 정상 종료한 뒤 검사기를 닫고, 마지막에 서버 창에서 `Ctrl+C`로 종료한다.
- **연결이 안 됨** — 서버 프로세스가 실행 중인지, 클라이언트가 올바른 UDP 포트를 사용하는지 확인한다. 다른 PC에서 접속한다면 서버가 해당 네트워크 인터페이스에서 수신 중인지와 Windows 방화벽의 UDP 인바운드 규칙을 확인한다.
- **직접 연결만 됨** — 검사기 수신 포트와 서버 전달 포트를 확인하고, 양방향 패킷 표시와 장애 설정 해제 여부를 확인한다.
- **`No module named PIL`** — 설치와 실행에 같은 Python 인터프리터를 사용한다.
- **`tkinter` 또는 `_tkinter` 오류** — Python 설치에서 Tcl/Tk 지원을 확인한다.
- **이미지가 보이지 않음** — 작은 PNG로 먼저 재현한 뒤 형식과 크기 한도, file_start 및 후속 조각의 전송 여부를 확인한다.

## 주요 기능

### Reliable UDP

- 자체 패킷 구조
- 연결 설정 및 해제
- ACK 기반 수신 확인
- Timeout 기반 재전송
- Sequence Number 기반 순서 보장
- 중복 패킷 제거
- CRC32 오류 검출
- Window 기반 흐름 제어
- 기본 혼잡 윈도우 조절
- 다중 클라이언트 독립 세션
- Heartbeat 기반 연결 상태 확인

### Chat Application

- GUI 기반 채팅
- 전체 채팅 및 귓속말
- Pillow 기반 WebP 이미지 압축
- 이미지 분할 전송 및 재조립

### UDP Relay Inspector

- 실제 UDP 데이터그램 중계
- 패킷 필드 시각화
- 송수신 패킷 기록
- 패킷 손실, 지연, 복제 및 손상 적용
- 실행 중 장애 설정 변경

## 시스템 구조

```mermaid
flowchart LR
    A[Client A] <-->|UDP| R[Relay Inspector]
    B[Client B] <-->|UDP| R
    R <-->|UDP| S[Server]
    R --> L[Packet Log]
    R --> V[Packet Visualization]
    R --> F[Fault Injection]
```

중계 검사기를 사용하지 않는 직접 통신도 가능하다.

## 저장소 구조

| 경로 | 설명 |
|---|---|
| src/chat | 신뢰성 UDP 채팅 프로그램 |
| src/relay | UDP 중계 검사기 |
| src/android | Android 확장 클라이언트 |
| docs | 프로젝트 관련 문서 |
| results | 시험 결과 및 로그 |
| assets | 스크린샷 및 이미지 자료 |
| ai | AI 활용 기록 |
| tests | 프로젝트 공통 검증 자료 |

## 자동 시험

채팅 프로그램:

```powershell
cd src/chat
python -m unittest discover -v
```

중계 검사기:

```powershell
cd src/relay
python -m unittest discover -v
```

실제 중계 연동 시험:

```powershell
cd src/relay
python test_real_chat.py ../chat
```

Windows 로컬 환경에서 채팅 프로그램 자동 시험 25건과
중계 검사기 자동 시험 8건이 통과하였다.

## 주요 구현 설정

| 항목 | 설정 |
|---|---|
| 재전송 Timeout | 0.3초 |
| 최대 재전송 횟수 | 12회 |
| Heartbeat 주기 | 20초 |
| 무응답 세션 정리 | 60초 |
| 이미지 원본 제한 | 30MB |
| 압축 이미지 제한 | 512KiB |

## 비교 시험

### 기존 시험

로컬 고정 시드, 손실률 20%, 메시지 30건 조건에서 다음 결과를 얻었다.

| 방식 | 수신 건수 | 수신 성공률 |
|---|---:|---:|
| 일반 UDP | 26/30 | 86.7% |
| 자체 신뢰성 UDP | 30/30 | 100% |

자체 신뢰성 UDP는 11회 재전송했다.

### 재측정

동일 PC 루프백에서 고정 시드 17, 인위적 지연 0ms, 조건당 텍스트 메시지 30건으로 한 차례씩 실행했다.

| 설정 손실률 | 일반 UDP 수신 | 신뢰성 UDP 수신 | 신뢰성 UDP 재전송 |
| ---: | ---: | ---: | ---: |
| 0% | 30/30 (100%) | 30/30 (100%) | 0회 |
| 10% | 28/30 (93.33%) | 30/30 (100%) | 4회 |
| 20% | 26/30 (86.67%) | 30/30 (100%) | 12회 |
| 30% | 23/30 (76.67%) | 30/30 (100%) | 20회 |

이 수치는 지정된 로컬 조건에서의 결과다. [재측정 원본 CSV](results/csv/udp-loss-results.csv)

## 알려진 제한 사항

- 표준 TCP 전체를 구현한 프로그램은 아니다.
- 재전송 한도를 초과하면 전송 실패가 발생할 수 있다.
- Android 실기기 동작에 대한 검증은 제한적이다.
- 시험 결과는 실행 환경 및 장애 조건에 따라 달라질 수 있다.

## 팀 구성

동의대학교 컴퓨터공학과 데이터통신 13조.

| 팀원 | 담당 영역 |
| --- | --- |
| 임상우 (팀장) | 흐름·혼잡 제어, 채팅 GUI, Heartbeat |
| 김태연 | 연결 설정·종료, 다중 세션 관리 |
| 강민준 | ACK·타임아웃 재전송, 손실 복구 검증 |
| 박린주 | 수신 순서 복원, 중복 제거, 이미지 재조립 |
| 김하연 | CRC32 오류 검출, 이미지 첨부·검증 |

표는 프로젝트 담당 영역을 정리한 것이다. 슬라이드별 발표 담당과 확인된 개인별 작업 근거는 최종보고서에 기재했다.
