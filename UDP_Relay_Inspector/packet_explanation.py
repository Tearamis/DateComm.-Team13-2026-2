"""Interpret selected values against the actual UDP Chat datagram and relay outcome."""
from chat_frames import unpack
from protocol import ProtocolError, calculate_checksum, decode_packet

KINDS = {
    'SYN': '상대에게 새 UDP Chat 연결을 시작하자고 요청합니다.',
    'SYN_ACK': '연결 요청을 확인하고 SYN에 응답합니다.',
    'ACK': '상대에게 수신 확인을 돌려보내는 패킷입니다.',
    'CHAT': '사용자 메시지 또는 채팅 앱의 제어·첨부 데이터를 운반합니다.',
    'HELLO': '연결 설정 후 채팅 세션 등록을 요청합니다.',
    'HEARTBEAT': '서버가 클라이언트에 연결 상태를 확인합니다.',
    'HEARTBEAT_ACK': '클라이언트가 서버의 연결 확인 요청에 응답합니다.',
    'HELLO_OK': '서버가 채팅 세션 등록 요청에 응답합니다.',
    'FIN': '상대에게 이 세션을 종료하자고 요청합니다.',
    'FIN_ACK': '상대의 종료 요청을 확인합니다.',
    'BUSY': '상대에게 연결을 받을 수 없는 상태임을 알리는 유형입니다.',
}


def read_packet(data):
    if data is None:
        return None, None
    try:
        packet = decode_packet(data)
        return packet, packet.checksum == calculate_checksum(packet)
    except (ProtocolError, ValueError, RecursionError):
        return None, None


def outcome(before, after, actions):
    if before is None:
        return ''
    if after is None:
        reason = next((action for action in actions if '폐기' in action or '오류' in action or '초과' in action), '')
        return '중계 송신 실패 · ' + reason if reason else '중계에서 송신한 패킷이 없습니다.'
    packet, valid = read_packet(after)
    if packet is None:
        return '송신됨 · UDP Chat 형식 해석 실패. 수신 앱이 정상 패킷으로 처리할 수 없습니다.'
    if not valid:
        return '송신됨 · CRC32 불일치. 수신 앱에 도달하더라도 정상 패킷으로 처리할 수 없습니다.'
    return '중계 소켓에서 송신됨 · CRC32 일치. 상대 앱 수신 여부는 이 기록에서 확인할 수 없습니다.'


def interpret(key, value, data):
    packet, valid = read_packet(data)
    if key == 'opaque':
        return '이 바이트열은 완전한 JSON 객체가 아닙니다. 필드를 읽을 수 없습니다.'
    if key == 'syntax':
        return '이 구간은 JSON을 구분하는 문자입니다. 채팅 본문이나 제어값을 운반하지 않습니다.'
    if key == 'version':
        return ('버전 1 규격으로 해석할 수 있습니다.' if type(value) is int and value == 1 else
                f'버전 {value!s}로 표시됩니다. 이 채팅 구현은 버전 1 패킷을 받습니다.')
    if packet is None:
        return '필드 값은 읽혔지만 패킷의 UDP Chat 형식 검증에 실패했습니다.'
    if hasattr(packet,key) and value != getattr(packet,key):
        return '중복 필드의 값입니다. JSON 해석에 실제로 적용된 값은 이 필드의 마지막 값입니다.'
    kind=packet.kind
    if key == 'checksum':
        if packet.checksum is None:
            return 'CRC32 값이 없습니다. 수신 앱의 오류 검증을 통과할 수 없습니다.'
        return ('이 패킷의 재계산 CRC32와 일치합니다.' if valid else
                '재계산 CRC32와 불일치합니다. 받은 앱은 정상 패킷으로 처리하지 않습니다.')
    if key == 'kind':
        if kind == 'ACK' and packet.ack is None:
            return '연결 설정에 쓰이는 ACK입니다. 특정 CHAT 순번을 확인하지 않습니다.'
        if kind == 'ACK':
            return f'상대가 보낸 {packet.ack}번 CHAT을 받았다고 회신합니다.'
        if kind == 'CHAT' and packet.seq is not None:
            return f'{packet.seq}번 CHAT입니다. ' + KINDS[kind]
        return KINDS.get(kind,f'종류 값이 {kind!r}입니다. 이 값의 역할은 정의되어 있지 않습니다.')
    if key == 'seq':
        if value is None:
            return f'이 {kind} 패킷에는 CHAT 데이터 순번이 없습니다.'
        return (f'보낸 쪽이 이 CHAT을 {value}번으로 보냈습니다. 수신 성공은 이 순번만으로 알 수 없습니다.'
                if kind == 'CHAT' else f'{kind} 패킷에 순번 {value}가 실려 있습니다.')
    if key == 'ack':
        if value is None:
            return ('특정 CHAT에 대한 수신 확인이 없는 연결 ACK입니다.' if kind == 'ACK'
                    else f'이 {kind}는 특정 CHAT 순번에 대한 확인 번호를 싣지 않았습니다.')
        if value == 0:
            return '확인 번호가 0입니다. 1부터 시작하는 실제 CHAT 순번을 확인하지 않습니다.'
        return (f'{value}번 CHAT을 수신했다고 회신합니다. 이 ACK가 무결해야 송신 측에서 처리할 수 있습니다.'
                if kind == 'ACK' else f'확인 번호 {value}가 있지만 이 패킷은 {kind} 유형입니다.')
    if key == 'flags':
        return (f'{kind}에 함께 실린 제어 표시입니다. ' + ', '.join(value) if value
                else f'{kind}에 추가 제어 플래그가 없습니다.')
    if key == 'window':
        if value is None:
            return '이 패킷은 자신의 수신 가능량을 알리지 않습니다.'
        if value == 0:
            return '수신 가능량을 0개로 알립니다. 상대는 이 값이 적용되는 동안 새 데이터 송신을 대기합니다.'
        return f'수신 가능량을 {value}패킷으로 알립니다. 실제 동시 송신량은 상대의 윈도우 설정에도 영향을 받습니다.'
    if key == 'data_length':
        if value is None:
            return f'이 {kind} 패킷에는 메시지 길이 선언이 없습니다.'
        actual=len(packet.message.encode('utf-8'))
        return (f'메시지 길이가 {value}바이트라고 선언했고 실제 UTF-8 길이와 일치합니다.' if value==actual else
                f'선언은 {value}바이트지만 실제로는 {actual}바이트입니다. CHAT이면 길이 검증에서 거부됩니다.')
    if key == 'message':
        if kind in ('HEARTBEAT', 'HEARTBEAT_ACK'):
            return '연결 확인 요청과 응답을 짝짓는 식별자입니다.'
        if not value:
            return f'이 {kind} 패킷에는 채팅 본문이 없습니다.'
        try:
            app=unpack(value)
        except (ValueError, RecursionError):
            app=None
        if not app:
            return f'{len(value.encode("utf-8"))}바이트의 메시지 본문입니다.'
        category=app.get('kind')
        if category=='text':
            if app.get('private') or app.get('to'):
                return '채팅 앱이 지정한 상대에게 보낼 개인 메시지입니다.'
            return '채팅 앱의 전체 메시지입니다.'
        if category=='file_start':
            return f'첨부 {app.get("name","")}의 메타데이터입니다. 전체 압축 파일 크기는 {app.get("size","미지정")}바이트입니다.'
        if category=='file':
            index=app.get('index')
            position=f'{index+1}번째' if type(index) is int else '번호 미지정'
            return f'첨부 이미지의 {position} 조각을 운반합니다.'
        if category=='join':
            return f'닉네임 {app.get("name","")}의 채팅 참여 등록을 요청하거나 알립니다.'
        return f'채팅 앱의 {category!s} 응용 프레임입니다.'
    return '이 필드에 정의된 구체 동작은 없습니다.'

