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

## 설치 및 실행

Python 3.10 이상의 실행 환경을 준비한다.

```powershell
cd src/chat
python -m pip install -r requirements.txt
```

서버 및 클라이언트 실행:

```powershell
python server.py
python client.py
```

세부 실행 옵션과 GUI 실행 절차는
[src/chat/README.md](src/chat/README.md)를 참고한다.

중계 검사기의 실행 방법은
[src/relay/README.md](src/relay/README.md)를 참고한다.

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

로컬 고정 시드, 손실률 20%, 메시지 30건 조건:

| 방식 | 수신 건수 | 수신 성공률 |
|---|---:|---:|
| 일반 UDP | 26/30 | 86.7% |
| 자체 신뢰성 UDP | 30/30 | 100% |

자체 신뢰성 UDP에서는 11회의 재전송이 기록되었다.
해당 결과는 지정된 시험 조건의 결과이며,
모든 네트워크 환경에서의 전달 성공을 보장하지 않는다.

## 알려진 제한 사항

- 표준 TCP 전체를 구현한 프로그램은 아니다.
- 재전송 한도를 초과하면 전송 실패가 발생할 수 있다.
- Android 실기기 동작에 대한 검증은 제한적이다.
- 시험 결과는 실행 환경 및 장애 조건에 따라 달라질 수 있다.

## 팀 구성

동의대학교 컴퓨터공학과 데이터통신 13조.

팀원별 담당 업무와 실제 기여 기록은
최종 제출 문서에서 별도로 관리한다.