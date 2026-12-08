"""Exact UTF-8 byte ranges of the serialized JSON wire format."""
from dataclasses import dataclass
import json

FIELD_INFO = {
    'version': ('버전', '#6883e1', '송신자가 사용한 UDP Chat 자체 프로토콜 버전입니다.'),
    'kind': ('종류', '#2fc9a1', '패킷의 역할을 정합니다. SYN 계열은 연결을 열고, CHAT은 데이터를 보내며, ACK는 수신을 확인합니다.'),
    'seq': ('순번', '#e3a647', '송신한 CHAT의 순번입니다. 수신 측이 순서를 복원하고 중복을 걸러내는 데 씁니다.'),
    'ack': ('확인 번호', '#dfa5f6', '받았다고 회신하는 CHAT 순번입니다. null이면 특정 데이터 순번의 확인이 아닙니다.'),
    'flags': ('제어 플래그', '#67c4ed', '연결·확인·종료 제어 신호의 표지입니다. 빈 배열은 플래그가 없음을 뜻합니다.'),
    'window': ('윈도우', '#80d96d', '수신 측이 알려 주는 가용 상태입니다. 송신 측의 동시 전송량 결정에 쓰입니다.'),
    'data_length': ('데이터 길이', '#f7c17b', 'message를 UTF-8로 인코딩한 길이입니다. JSON 키와 따옴표는 선언 길이에 포함되지 않습니다.'),
    'checksum': ('CRC32', '#ffa0aa', '채팅 프로토콜이 계산하는 오류 검출 값입니다. 수신 측은 재계산한 값과 비교합니다.'),
    'message': ('메시지', '#55d6ca', '실제 채팅 내용 또는 @chat1 응용 프레임입니다. 이미지의 경우 메타데이터나 이미지 조각이 들어갑니다.'),
    'syntax': ('JSON 구분자', '#526582', '중괄호, 쉼표, 공백 등 JSON 구조를 구분하는 바이트입니다.'),
    'opaque': ('해석 불가', '#f0878a', '변경된 바이트가 UTF-8 JSON 객체로 해석되지 않습니다.'),
}
DECODER = json.JSONDecoder()


@dataclass(frozen=True)
class Span:
    key: str
    start: int
    stop: int
    value: object = None

    @property
    def width(self):
        return self.stop-self.start


def wire_spans(raw):
    if not raw:
        return []
    try:
        text=raw.decode('utf-8')
        offsets=[0]
        for char in text:
            offsets.append(offsets[-1]+len(char.encode('utf-8')))
        fields=[]
        pos=len(text)-len(text.lstrip())
        if text[pos]!='{':
            raise ValueError
        pos+=1
        while True:
            while text[pos].isspace():
                pos+=1
            if text[pos]=='}':
                if text[pos+1:].strip():
                    raise ValueError
                break
            start=pos
            name,pos=DECODER.raw_decode(text,pos)
            if not isinstance(name,str):
                raise ValueError
            while text[pos].isspace():
                pos+=1
            if text[pos]!=':':
                raise ValueError
            pos+=1
            while text[pos].isspace():
                pos+=1
            value,pos=DECODER.raw_decode(text,pos)
            fields.append(Span(name,offsets[start],offsets[pos],value))
            while text[pos].isspace():
                pos+=1
            if text[pos]=='}':
                if text[pos+1:].strip():
                    raise ValueError
                break
            if text[pos]!=',':
                raise ValueError
            pos+=1
            if text[pos:].lstrip().startswith('}'):
                raise ValueError
        parts=[]
        last=0
        for span in fields:
            if span.start>last:
                parts.append(Span('syntax',last,span.start))
            parts.append(span)
            last=span.stop
        if last<len(raw):
            parts.append(Span('syntax',last,len(raw)))
        return parts
    except (ValueError, IndexError, RecursionError):
        return [Span('opaque',0,len(raw))]

