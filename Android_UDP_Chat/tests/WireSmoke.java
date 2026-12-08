package edu.deu.udpchat;

import java.util.concurrent.*;
import org.json.JSONObject;

public final class WireSmoke {
    public static void main(String[] args) throws Exception {
        CountDownLatch joined = new CountDownLatch(1);
        CountDownLatch message = new CountDownLatch(1);
        CountDownLatch image = new CountDownLatch(1);
        int[] peer = {0};
        ChatConnection socket=new ChatConnection("127.0.0.1",Integer.parseInt(args[0]),"안드로이드",new ChatConnection.Listener() {
            public void status(String text,boolean connected) { System.out.println(text); }
            public void message(String text) { System.out.println(text); }
            public void frame(JSONObject data) {
                switch(data.optString("kind")) {
                    case "join": if("윈도우".equals(data.optString("name"))) { peer[0]=data.optInt("peer"); joined.countDown(); } break;
                    case "text": if("서버에서 보낸 답장".equals(data.optString("text")) && data.optBoolean("private")) message.countDown(); break;
                    case "file": if("YWJj".equals(data.optString("chunk"))) image.countDown(); break;
                }
            }
        });
        Thread worker=new Thread(socket);
        worker.start();
        try {
            if(!joined.await(8,TimeUnit.SECONDS)) throw new AssertionError("roster");
            if(!socket.send(ChatConnection.app(ChatConnection.frame("text","to",peer[0],"text","한글 😀 / \"따옴표\""))))
                throw new AssertionError("queue");
            if(!message.await(8,TimeUnit.SECONDS)) throw new AssertionError("private response");
            if(!image.await(8,TimeUnit.SECONDS)) throw new AssertionError("image frame");
            System.out.println("PASS: roster, bidirectional private Korean message and attachment frame");
        } finally {
            socket.disconnect();
            worker.join(4000);
        }
    }
}

