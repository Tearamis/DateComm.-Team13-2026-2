package edu.deu.udpchat;

import android.app.*;
import android.content.*;
import android.database.Cursor;
import android.graphics.*;
import android.graphics.drawable.*;
import android.net.Uri;
import android.os.Bundle;
import android.provider.OpenableColumns;
import android.text.InputType;
import android.util.Base64;
import android.view.Gravity;
import android.view.View;
import android.widget.*;
import java.io.*;
import java.nio.ByteBuffer;
import java.util.*;
import org.json.JSONObject;

public final class MainActivity extends Activity implements ChatConnection.Listener {
    private static final int BG=0xff101722, PANEL=0xff192638, TEXT=0xffedf5fc, MUTED=0xffb3c4d7, MINT=0xff73dfce;
    private static final int IMAGE_PICK=10, IMAGE_SAVE=11, LIMIT=30_000_000, PREVIEW_LIMIT=512*1024, CHUNK=540;
    private final Map<Integer,String> users=new TreeMap<>();
    private final ArrayList<Integer> recipients=new ArrayList<>();
    private final Map<String,Incoming> transfers=new HashMap<>();
    private EditText host, port, name, composer;
    private Button connect, send, attach;
    private TextView status;
    private Spinner target;
    private ScrollView scroll;
    private LinearLayout transcript;
    private ChatConnection connection;
    private int generation;
    private byte[] saving;
    private boolean uploading;

    @Override public void onCreate(Bundle instance) {
        super.onCreate(instance);
        getWindow().setStatusBarColor(BG);
        getWindow().setNavigationBarColor(BG);
        LinearLayout root=vertical();
        root.setBackgroundColor(BG);
        root.setPadding(dp(16),dp(16),dp(16),dp(12));
        if(android.os.Build.VERSION.SDK_INT>=35) root.setOnApplyWindowInsetsListener((view,insets) -> {
            android.graphics.Insets system=insets.getInsets(android.view.WindowInsets.Type.systemBars()
                    |android.view.WindowInsets.Type.displayCutout()|android.view.WindowInsets.Type.ime());
            view.setPadding(dp(16)+system.left,dp(16)+system.top,dp(16)+system.right,dp(12)+system.bottom);
            return android.view.WindowInsets.CONSUMED;
        });
        setContentView(root);
        TextView title=label("UDP 채팅",26,TEXT);
        title.setTypeface(null,Typeface.BOLD);
        root.addView(title);
        status=label("연결 대기",13,MINT);
        root.addView(status,full(8));

        LinearLayout settings=vertical();
        settings.setPadding(dp(10),dp(6),dp(10),dp(6));
        settings.setBackground(back(PANEL,14));
        root.addView(settings,full(8));
        LinearLayout address=new LinearLayout(this);
        host=field("서버 IP 또는 호스트",getPreferences(0).getString("host",""));
        host.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_URI);
        address.addView(host,new LinearLayout.LayoutParams(0,dp(51),1));
        port=field("포트",getPreferences(0).getString("port","5000"));
        port.setInputType(InputType.TYPE_CLASS_NUMBER);
        address.addView(port,new LinearLayout.LayoutParams(dp(85),dp(51)));
        settings.addView(address);
        LinearLayout identity=new LinearLayout(this);
        name=field("닉네임",getPreferences(0).getString("name","안드로이드"));
        identity.addView(name,new LinearLayout.LayoutParams(0,dp(51),1));
        connect=button("연결");
        connect.setOnClickListener(view -> toggle());
        identity.addView(connect,new LinearLayout.LayoutParams(dp(100),dp(51)));
        settings.addView(identity);
        target=new Spinner(this);
        settings.addView(target,new LinearLayout.LayoutParams(-1,dp(44)));
        refreshUsers();

        scroll=new ScrollView(this);
        scroll.setFillViewport(false);
        transcript=vertical();
        transcript.setPadding(0,dp(8),0,dp(8));
        scroll.addView(transcript);
        root.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));

        LinearLayout bar=new LinearLayout(this);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        attach=button("이미지");
        attach.setOnClickListener(v -> selectImage());
        bar.addView(attach,new LinearLayout.LayoutParams(-2,dp(52)));
        composer=field("메시지 입력","");
        composer.setSingleLine();
        composer.setOnEditorActionListener((view,id,event) -> { sendText(); return true; });
        bar.addView(composer,new LinearLayout.LayoutParams(0,dp(52),1));
        send=button("전송");
        send.setOnClickListener(v -> sendText());
        bar.addView(send,new LinearLayout.LayoutParams(-2,dp(52)));
        root.addView(bar);
        setState(false,false);
    }

    private int dp(float value) { return Math.round(value*getResources().getDisplayMetrics().density); }
    private LinearLayout vertical() { LinearLayout layout=new LinearLayout(this); layout.setOrientation(1); return layout; }
    private LinearLayout.LayoutParams full(int top) {
        LinearLayout.LayoutParams out=new LinearLayout.LayoutParams(-1,-2); out.topMargin=dp(top); return out;
    }
    private android.graphics.drawable.GradientDrawable back(int color,int corner) {
        android.graphics.drawable.GradientDrawable out=new android.graphics.drawable.GradientDrawable();
        out.setColor(color); out.setCornerRadius(dp(corner)); return out;
    }
    private TextView label(String value,int size,int color) {
        TextView out=new TextView(this); out.setText(value); out.setTextSize(size); out.setTextColor(color); return out;
    }
    private EditText field(String hint,String value) {
        EditText out=new EditText(this); out.setSingleLine(); out.setText(value);
        out.setTextColor(TEXT); out.setHintTextColor(MUTED); out.setHint(hint); out.setTextSize(15); return out;
    }
    private Button button(String value) {
        Button out=new Button(this); out.setText(value); out.setAllCaps(false); return out;
    }

    private void toggle() {
        if(connection!=null) {
            connection.disconnect();
            status.setText("연결 해제 중");
            setState(false,true);
            return;
        }
        String address=host.getText().toString().trim(), nickname=name.getText().toString().trim();
        int number;
        try { number=Integer.parseInt(port.getText().toString()); } catch(NumberFormatException e) { number=0; }
        if(address.isEmpty() || number<1 || number>65535 || nickname.isEmpty()
                || nickname.codePointCount(0,nickname.length())>16 || nickname.chars().anyMatch(c -> c<32)) {
            status.setText("서버 주소·포트와 1~16자 닉네임을 확인하세요."); return;
        }
        getPreferences(0).edit().putString("host",address).putString("port",Integer.toString(number))
                .putString("name",nickname).apply();
        final int identity=++generation;
        connection=new ChatConnection(address,number,nickname,new ChatConnection.Listener() {
            public void status(String text,boolean connected) { runOnUiThread(() -> {
                if(identity==generation) MainActivity.this.status(text,connected);
            }); }
            public void message(String text) { runOnUiThread(() -> {
                if(identity==generation) MainActivity.this.message(text);
            }); }
            public void frame(JSONObject data) { runOnUiThread(() -> {
                if(identity==generation) MainActivity.this.frame(data);
            }); }
        });
        setState(false,true);
        new Thread(connection,"UDP Chat").start();
    }

    private void setState(boolean connected,boolean busy) {
        host.setEnabled(!busy&&!connected); port.setEnabled(!busy&&!connected); name.setEnabled(!busy&&!connected);
        connect.setEnabled(!busy); connect.setText(connected?"연결 해제":"연결");
        composer.setEnabled(connected); send.setEnabled(connected);
        attach.setEnabled(connected&&!uploading);
    }

    @Override public void status(String text,boolean connected) {
        status.setText(text);
        if(!connected && "연결 대기".equals(text)) {
            connection=null;
            users.clear(); transfers.clear(); refreshUsers();
        }
        setState(connected,!connected&&connection!=null);
    }

    private void refreshUsers() {
        int selected=recipient();
        recipients.clear(); recipients.add(-1); recipients.add(0);
        ArrayList<String> names=new ArrayList<>();
        names.add("받는 사람을 선택하세요"); names.add("전체 채팅");
        for(Map.Entry<Integer,String> user:users.entrySet()) {
            recipients.add(user.getKey()); names.add(user.getValue()+" · #"+user.getKey());
        }
        ArrayAdapter<String> adapter=new ArrayAdapter<String>(this,android.R.layout.simple_spinner_item,names) {
            @Override public View getView(int p,View recycled,android.view.ViewGroup parent) {
                View view=super.getView(p,recycled,parent);
                if(view instanceof TextView) ((TextView)view).setTextColor(TEXT);
                return view;
            }
        };
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        target.setAdapter(adapter);
        if(recipients.contains(selected)) target.setSelection(recipients.indexOf(selected));
        else { target.setSelection(0); if(selected>0) message("선택한 상대의 접속이 종료됐습니다."); }
    }

    private int recipient() {
        int selected=target==null?-1:target.getSelectedItemPosition();
        return selected>=0&&selected<recipients.size()?recipients.get(selected):0;
    }

    private void sendText() {
        String text=composer.getText().toString().trim();
        if(text.isEmpty()||connection==null) return;
        int to=recipient();
        if(to<0) { message("받는 사람을 다시 선택하세요."); return; }
        String frame=ChatConnection.app(ChatConnection.frame("text","to",to,"text",text));
        if(ChatConnection.utf8(text).length>600 || ChatConnection.utf8(frame).length>980) {
            status.setText("메시지가 너무 깁니다."); return;
        }
        if(connection.send(frame)) {
            message("나 · "+(to==0?"전체":users.get(to))+"  "+text);
            composer.setText("");
        }
    }

    @Override public void message(String text) {
        TextView line=label(text,15,TEXT);
        line.setPadding(dp(12),dp(8),dp(12),dp(8));
        line.setTextIsSelectable(true);
        line.setBackground(back(PANEL,10));
        transcript.addView(line,full(6));
        latest();
    }

    private void latest() {
        while(transcript.getChildCount()>180) {
            View child=transcript.getChildAt(0);
            if (child instanceof ImageView) {
                Drawable drawable=((ImageView)child).getDrawable();
                if(drawable instanceof AnimatedImageDrawable) ((AnimatedImageDrawable)drawable).stop();
            }
            transcript.removeViewAt(0);
        }
        scroll.post(() -> scroll.fullScroll(View.FOCUS_DOWN));
    }

    @Override public void frame(JSONObject data) {
        String kind=data.optString("kind");
        int peer=data.optInt("peer");
        switch(kind) {
            case "join": users.put(peer,data.optString("name")); refreshUsers(); break;
            case "leave": users.remove(peer); refreshUsers(); break;
            case "text": message(users.getOrDefault(peer,"사용자 "+peer)
                    +(data.optBoolean("private")?" · 귓속말":"")+"  "+data.optString("text")); break;
            case "error": message(data.optString("text")); break;
            case "file_start": case "file": receiveImage(data,peer); break;
            default: break;
        }
    }

    private void selectImage() {
        Intent picker=new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType("image/*").putExtra(Intent.EXTRA_MIME_TYPES,new String[]{"image/png","image/jpeg","image/gif","image/webp"});
        startActivityForResult(picker,IMAGE_PICK);
    }

    @Override protected void onActivityResult(int request,int result,Intent data) {
        super.onActivityResult(request,result,data);
        if(result!=RESULT_OK||data==null||data.getData()==null) return;
        Uri file=data.getData();
        if(request==IMAGE_PICK && connection!=null && !uploading) {
            ChatConnection active=connection;
            int to=recipient();
            if(to<0) { message("받는 사람을 다시 선택하세요."); return; }
            if(to==0&&users.isEmpty()) { message("이미지를 받을 사용자가 없습니다.");return; }
            uploading=true; attach.setEnabled(false);
            new Thread(() -> prepareImage(file,active,to),"Image preparation").start();
        } else if(request==IMAGE_SAVE && saving!=null) {
            try(OutputStream out=getContentResolver().openOutputStream(file)) {
                if(out==null) throw new IOException("저장 경로를 열 수 없습니다.");
                out.write(saving); message("WebP 이미지 저장 완료");
            } catch(IOException error) { message("저장 오류 · "+error.getMessage()); }
            finally { saving=null; }
        }
    }

    private void prepareImage(Uri uri,ChatConnection active,int to) {
        try {
            String filename="image.webp";
            try(Cursor found=getContentResolver().query(uri,new String[]{OpenableColumns.DISPLAY_NAME},null,null,null)) {
                if(found!=null&&found.moveToFirst()) filename=found.getString(0);
            }
            if(filename==null||filename.length()>64||!filename.toLowerCase(Locale.ROOT).matches(".*[.](png|jpe?g|gif|webp)"))
                throw new IOException("파일명은 64자 이내의 PNG·JPEG·GIF·WebP 이미지만 가능합니다.");
            byte[] original;
            try(InputStream input=getContentResolver().openInputStream(uri); ByteArrayOutputStream bytes=new ByteArrayOutputStream()) {
                if(input==null) throw new IOException("파일을 열 수 없습니다.");
                byte[] chunk=new byte[16384]; int count;
                while((count=input.read(chunk))>=0) {
                    if(bytes.size()+count>LIMIT) throw new IOException("원본 크기는 최대 30MB입니다.");
                    bytes.write(chunk,0,count);
                }
                original=bytes.toByteArray();
            }
            String extension=filename.substring(filename.lastIndexOf('.')+1).toLowerCase(Locale.ROOT);
            String expected=extension.equals("jpg")?"image/jpeg":"image/"+extension;
            Bitmap image=ImageDecoder.decodeBitmap(ImageDecoder.createSource(ByteBuffer.wrap(original)),(decoder,info,source) -> {
                if(!expected.equalsIgnoreCase(info.getMimeType())) throw new IllegalArgumentException("확장자와 이미지 형식이 다릅니다.");
                int width=info.getSize().getWidth(), height=info.getSize().getHeight();
                float factor=Math.min(1f,1440f/Math.max(width,height));
                decoder.setTargetSize(Math.max(1,Math.round(width*factor)),Math.max(1,Math.round(height*factor)));
                decoder.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);
            });
            byte[] preview=null;
            while(preview==null) {
                for(int quality : new int[]{82,65,48}) {
                    ByteArrayOutputStream encoded=new ByteArrayOutputStream();
                    if(!image.compress(Bitmap.CompressFormat.WEBP,quality,encoded)) throw new IOException("WebP 변환 실패");
                    if(encoded.size()<=PREVIEW_LIMIT) { preview=encoded.toByteArray(); break; }
                }
                if(preview==null) image=Bitmap.createScaledBitmap(image,Math.max(1,image.getWidth()*3/4),
                        Math.max(1,image.getHeight()*3/4),true);
            }
            String id=UUID.randomUUID().toString().replace("-","");
            if(!active.send(ChatConnection.app(ChatConnection.frame("file_start","to",to,"id",id,
                    "name",filename,"size",preview.length,"index",0,"chunk","")))) throw new IOException("연결이 종료됐습니다.");
            for(int index=0,offset=0;offset<preview.length;index++,offset+=CHUNK) {
                String chunk=Base64.encodeToString(preview,offset,Math.min(CHUNK,preview.length-offset),Base64.NO_WRAP);
                if(!active.send(ChatConnection.app(ChatConnection.frame("file","to",to,"id",id,
                         "size",preview.length,"index",index,"chunk",chunk)))) throw new IOException("전송이 중단됐습니다.");
            }
            final String caption=filename; final byte[] picture=preview;
            runOnUiThread(() -> showImage("나 · "+caption,picture));
        } catch(IOException | RuntimeException e) {
            runOnUiThread(() -> message("첨부 실패 · "+e.getMessage()));
        } finally {
            runOnUiThread(() -> { uploading=false; attach.setEnabled(send.isEnabled()); });
        }
    }

    private static final class Incoming {
        final String name;
        final int size;
        final ByteArrayOutputStream bytes=new ByteArrayOutputStream();
        Incoming(String name,int size) { this.name=name; this.size=size; }
    }

    private void receiveImage(JSONObject frame,int peer) {
        String key=peer+":"+frame.optString("id");
        if("file_start".equals(frame.optString("kind"))) {
            int size=frame.optInt("size");
            if(size>0&&size<=PREVIEW_LIMIT&&transfers.size()<8) transfers.put(key,new Incoming(frame.optString("name"),size));
            return;
        }
        Incoming item=transfers.get(key);
        if(item==null) return;
        try {
            byte[] bytes=Base64.decode(frame.optString("chunk"),Base64.DEFAULT);
            if(frame.optInt("index",-1)*CHUNK!=item.bytes.size() || bytes.length!=Math.min(CHUNK,item.size-item.bytes.size())) {
                transfers.remove(key); return;
            }
            item.bytes.write(bytes,0,bytes.length);
            if(item.bytes.size()==item.size) {
                transfers.remove(key);
                showImage(users.getOrDefault(peer,"사용자 "+peer)+" · "+item.name,item.bytes.toByteArray());
            }
        } catch(IllegalArgumentException error) { transfers.remove(key); }
    }

    private void showImage(String caption,byte[] bytes) {
        try {
            Drawable drawable=ImageDecoder.decodeDrawable(ImageDecoder.createSource(ByteBuffer.wrap(bytes)),(decoder,info,source) -> {
                int width=info.getSize().getWidth(),height=info.getSize().getHeight();
                float scale=Math.min(1f,680f/Math.max(width,height));
                decoder.setTargetSize(Math.max(1,Math.round(width*scale)),Math.max(1,Math.round(height*scale)));
            });
            message(caption);
            ImageView image=new ImageView(this);
            image.setScaleType(ImageView.ScaleType.FIT_CENTER);
            image.setAdjustViewBounds(true);
            image.setMaxHeight(dp(280));
            image.setImageDrawable(drawable);
            image.setContentDescription(caption+" · 길게 눌러 저장");
            image.setOnLongClickListener(view -> {
                saving=bytes;
                Intent save=new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                        .setType("image/webp").putExtra(Intent.EXTRA_TITLE,"udp-chat-image.webp");
                startActivityForResult(save,IMAGE_SAVE);
                return true;
            });
            transcript.addView(image,full(4));
            if(drawable instanceof AnimatedImageDrawable) {
                AnimatedImageDrawable animation=(AnimatedImageDrawable)drawable;
                animation.setRepeatCount(AnimatedImageDrawable.REPEAT_INFINITE); animation.start();
            }
            latest();
        } catch(IOException | RuntimeException error) { message("이미지 표시 실패 · "+error.getMessage()); }
    }

    @Override protected void onDestroy() {
        generation++;
        if(connection!=null) connection.disconnect();
        super.onDestroy();
    }
}

