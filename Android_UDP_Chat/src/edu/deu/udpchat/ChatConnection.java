package edu.deu.udpchat;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.zip.CRC32;
import org.json.*;

final class ChatConnection implements Runnable {
    interface Listener { void status(String text, boolean connected); void message(String text); void frame(JSONObject frame); }
    private static final long TIMEOUT = 300;
    private final String host, name;
    private final int port;
    private final Listener listener;
    private final Queue<String> outgoing = new ConcurrentLinkedQueue<>();
    private final Map<Long, Pending> pending = new LinkedHashMap<>();
    private final Map<Long, Packet> incoming = new HashMap<>();
    private DatagramSocket socket;
    private volatile boolean closing, connected;
    private long next = 1, expected = 1, lastHeartbeat;
    private int remoteWindow = 4;
    private double congestionWindow = 4;

    ChatConnection(String host, int port, String name, Listener listener) {
        this.host=host; this.port=port; this.name=name; this.listener=listener;
    }

    boolean send(String frame) {
        return connected && !closing && utf8(frame).length <= 1024 && outgoing.offer(frame);
    }

    void disconnect() { closing = true; }

    static byte[] utf8(String value) { return value.getBytes(StandardCharsets.UTF_8); }
    private static long now() { return System.nanoTime()/1_000_000L; }

    static JSONObject frame(String kind, Object... pairs) {
        JSONObject result=new JSONObject();
        try {
            result.put("kind",kind);
            for (int i=0;i<pairs.length;i+=2) result.put((String)pairs[i],pairs[i+1]);
        } catch (JSONException error) { throw new IllegalArgumentException(error); }
        return result;
    }

    static String app(JSONObject json) { return "@chat1:"+json; }

    static String quoted(String text) {
        StringBuilder out=new StringBuilder("\"");
        for (int i=0;i<text.length();i++) {
            char c=text.charAt(i);
            switch (c) {
                case '"': out.append("\\\""); break;
                case '\\': out.append("\\\\"); break;
                case '\b': out.append("\\b"); break;
                case '\f': out.append("\\f"); break;
                case '\n': out.append("\\n"); break;
                case '\r': out.append("\\r"); break;
                case '\t': out.append("\\t"); break;
                default: if(c<32) out.append(String.format(Locale.ROOT,"\\u%04x",(int)c)); else out.append(c);
            }
        }
        return out.append('"').toString();
    }

    static final class Packet {
        final String kind, message;
        final Long seq, ack, window, size;
        final List<String> flags;
        Packet(String kind,String message,Long seq,Long ack,Long window,List<String> flags,Long size) {
            this.kind=kind; this.message=message; this.seq=seq; this.ack=ack;
            this.window=window; this.flags=flags; this.size=size;
        }
        String json(Long checksum) {
            StringBuilder list=new StringBuilder("[");
            for(String flag:flags) {
                if(list.length()>1) list.append(',');
                list.append(quoted(flag));
            }
            return "{\"ack\":"+ack+",\"checksum\":"+checksum+",\"data_length\":"+size+
                    ",\"flags\":"+list+"]"+",\"kind\":"+quoted(kind)+",\"message\":"+quoted(message)+
                    ",\"seq\":"+seq+",\"version\":1,\"window\":"+window+"}";
        }
        long checksum() {
            CRC32 crc=new CRC32(); crc.update(utf8(json(null))); return crc.getValue();
        }
        byte[] bytes() { return utf8(json(checksum())); }
        static Packet read(byte[] raw,int length) {
            try {
                if(length>4096) return null;
                JSONObject data=new JSONObject(new String(raw,0,length,StandardCharsets.UTF_8));
                if(data.getInt("version")!=1) return null;
                JSONArray array=data.getJSONArray("flags");
                List<String> flags=new ArrayList<>();
                for(int i=0;i<array.length();i++) flags.add(array.getString(i));
                Packet packet=new Packet(data.getString("kind"),data.optString("message",""),number(data,"seq"),
                        number(data,"ack"),number(data,"window"),flags,number(data,"data_length"));
                return packet.checksum()==data.getLong("checksum") ? packet : null;
            } catch(JSONException | IllegalArgumentException ignored) { return null; }
        }
        static Long number(JSONObject json,String key) throws JSONException {
            return json.isNull(key)?null:json.getLong(key);
        }
    }

    private static final class Pending {
        final byte[] bytes;
        long sent; int retries;
        Pending(byte[] bytes) { this.bytes=bytes; this.sent=now(); }
    }

    private void write(byte[] raw) throws IOException {
        try { socket.send(new DatagramPacket(raw,raw.length)); }
        catch(PortUnreachableException ignored) { /* UDP retry timer handles missing peers. */ }
    }

    private void control(String kind,String message,Long ack,String... flags) throws IOException {
        write(new Packet(kind,message,null,ack,(long)(4-incoming.size()),Arrays.asList(flags),null).bytes());
    }

    private Packet receive() throws IOException {
        byte[] bytes=new byte[4097];
        DatagramPacket packet=new DatagramPacket(bytes,bytes.length);
        try { socket.receive(packet); return Packet.read(bytes,packet.getLength()); }
        catch(SocketTimeoutException | PortUnreachableException ignored) { return null; }
    }

    @Override public void run() {
        listener.status("연결 중",false);
        try(DatagramSocket session=new DatagramSocket()) {
            socket=session;
            InetAddress endpoint=InetAddress.getByName(host);
            socket.connect(endpoint,port);
            socket.setSoTimeout(60);
            if (!handshake()) return;
            outgoing.offer(app(frame("join","name",name)));
            listener.status("연결됨 · "+host+":"+port,true);
            while(!closing) {
                transmit();
                Packet packet=receive();
                if(packet!=null && !handle(packet)) return;
                if(lastHeartbeat!=0 && now()-lastHeartbeat>=60000) throw new IOException("60초 동안 서버 연결 확인 신호가 없습니다.");
            }
            long deadline=now()+1200;
            while((!pending.isEmpty() || !outgoing.isEmpty()) && now()<deadline) {
                transmit();
                Packet packet=receive();
                if(packet!=null && !handle(packet)) return;
            }
            control("FIN","",null,"FIN");
            long finEnd=now()+500;
            while(now()<finEnd) {
                Packet packet=receive();
                if(packet!=null && "FIN_ACK".equals(packet.kind)) break;
            }
        } catch(IOException | RuntimeException e) {
            if(!closing) listener.message("연결 오류 · "+e.getMessage());
        } finally { connected=false; listener.status("연결 대기",false); }
    }

    private boolean handshake() throws IOException {
        boolean synAck=false;
        long deadline=now()+5000, nextControl=0;
        while(!closing && now()<deadline) {
            if(now()>=nextControl) {
                if(synAck) control("HELLO","",null);
                else control("SYN","",null,"SYN");
                nextControl=now()+TIMEOUT;
            }
            Packet reply=receive();
            if(reply==null) continue;
            if("SYN_ACK".equals(reply.kind)) {
                synAck=true;
                if(reply.window!=null) remoteWindow=Math.max(0,reply.window.intValue());
                control("ACK","",null,"ACK");
                nextControl=0;
            } else if("HELLO_OK".equals(reply.kind) && synAck) {
                connected=true;
                return true;
            } else if("HEARTBEAT".equals(reply.kind) && synAck) {
                lastHeartbeat=now();
                control("HEARTBEAT_ACK",reply.message,null);
            }
        }
        if(!closing) listener.message("연결 실패 · 서버 주소와 UDP 포트를 확인하세요.");
        return false;
    }

    private void transmit() throws IOException {
        long now=now();
        boolean reduced=false;
        for(Pending value:pending.values()) {
            if(now-value.sent<TIMEOUT) continue;
            if(value.retries>=12) throw new IOException("재전송 한도를 넘었습니다.");
            if(!reduced) { congestionWindow=Math.max(1,congestionWindow/2); reduced=true; }
            write(value.bytes);
            value.retries++; value.sent=now;
        }
        while(pending.size()<Math.min(remoteWindow,(int)congestionWindow)) {
            String text=outgoing.poll();
            if(text==null) break;
            long seq=next++;
            byte[] bytes=new Packet("CHAT",text,seq,null,4L,Collections.emptyList(),(long)utf8(text).length).bytes();
            write(bytes);
            pending.put(seq,new Pending(bytes));
        }
    }

    private boolean handle(Packet packet) throws IOException {
        switch(packet.kind) {
            case "ACK":
                if(packet.ack!=null) {
                    if(pending.remove(packet.ack)!=null) congestionWindow=Math.min(4,congestionWindow+1/congestionWindow);
                    if(packet.window!=null) remoteWindow=Math.max(0,packet.window.intValue());
                }
                break;
            case "CHAT":
                if(packet.seq==null || packet.seq<1 || packet.size==null || packet.size!=utf8(packet.message).length) break;
                if(packet.seq<expected) control("ACK","",packet.seq,"ACK");
                else if(packet.seq-expected<4) {
                    incoming.putIfAbsent(packet.seq,packet);
                    Packet nextPacket;
                    while((nextPacket=incoming.remove(expected))!=null) {
                        expected++;
                        control("ACK","",nextPacket.seq,"ACK");
                        deliver(nextPacket.message);
                    }
                    if(packet.seq>=expected) control("ACK","",packet.seq,"ACK");
                }
                break;
            case "SYN_ACK": control("ACK","",null,"ACK"); break;
            case "HEARTBEAT":
                lastHeartbeat=now(); control("HEARTBEAT_ACK",packet.message,null); break;
            case "FIN":
                control("FIN_ACK","",null,"FIN","ACK");
                listener.message("서버가 연결을 종료했습니다."); return false;
            default: break;
        }
        return true;
    }

    private void deliver(String text) {
        if(!text.startsWith("@chat1:")) { listener.message("서버  "+text); return; }
        try { listener.frame(new JSONObject(text.substring(7))); }
        catch(JSONException ignored) { /* Invalid application message. */ }
    }
}

