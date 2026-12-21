/* Fusion («تالار ادغام») and the Monster Cave («غار هیولا»).
   Screens: br_fusion (ready pairs), br_fuse (one creature's fusion card), br_cave (the cave),
   br_pair (choose two parents). API: breed/…
   The cave redraws from the answer of every action (no second request) and keeps ONE countdown
   interval however often it redraws. */
(function (K) {
  "use strict";

  K.addIcons({
    merge: '<circle cx="8.500" cy="12" r="5.500"/><circle cx="15.500" cy="12" r="5.500"/>',
    cave: '<path d="M3 20c0-9 3.500-15.500 9-15.500S21 11 21 20zM9 20c0-4 1-6.500 3-6.500s3 2.500 3 6.500"/>',
    hatch: '<path d="M12 3c3.500 0 6.500 5.500 6.500 10a6.500 6.500 0 0 1-13 0C5.500 8.500 8.500 3 12 3z"/><path d="m5.800 12 2.700 1.800 2-2.300 1.500 2.300 2-2.300 1.800 2.300 2.400-1.800"/>'
  });

  var HALL = 2;   // SECTION_HALL_REQ["fusion"] / ["breeding"] — the server enforces it

  function pct(x) { return '<span class="num">' + Number(x) + "%</span>"; }
  function rar(r) { return '<b class="c-' + r + '">' + K.esc(K.rarLabel(r)) + "</b>"; }
  function noop() {}
  function fmt(x) { return Number(x || 0).toLocaleString("en-US"); }
  /* Countdowns that survive in-place redraws: each call replaces the previous interval of its
     channel (K.timers starts a new one every time and only navigation clears them).
     <span class="timer" data-left="seconds" data-done="text">, <div class="progress" data-br-left data-br-total><i>. */
  var ticking = {};
  function live(root, channel, onDone) {
    if (ticking[channel]) clearInterval(ticking[channel]);
    ticking[channel] = null;
    var els = Array.prototype.slice.call(root.querySelectorAll(".timer[data-left]")), bars = Array.prototype.slice.call(root.querySelectorAll("[data-br-left]"));
    if (!els.length && !bars.length) return;
    var t0 = Date.now() / 1000, fired = false;
    function tick() {
      var gone = Date.now() / 1000 - t0;
      els.forEach(function (el) {
        if (el._done) return;
        var left = Number(el.dataset.left) - gone;
        if (left <= 0) { el._done = true; el.classList.add("done"); el.innerHTML = K.ic("check") + (el.dataset.done || "آماده"); if (!fired && onDone) { fired = true; onDone(el); } }
        else el.innerHTML = K.ic("clock") + '<span class="num">' + K.clock(left) + "</span>";
      });
      bars.forEach(function (el) {
        var total = Number(el.dataset.brTotal), left = Number(el.dataset.brLeft) - gone;
        var rf = el.querySelector(".rf");
        if (rf && total > 0) { rf.style.strokeDashoffset = (RING_C * Math.max(0, Math.min(1, left / total))).toFixed(1); return; }
        if (total > 0 && el.firstChild) el.firstChild.style.width = (Math.max(0, Math.min(1, 1 - left / total)) * 100).toFixed(1) + "%";
      });
    }
    tick(); ticking[channel] = K.every(1000, tick);
  }
  function bar(left, total, kind) {
    var ratio = total > 0 ? 1 - left / total : 1;
    return '<div class="progress ' + (kind || "") + '" data-br-left="' + Number(left) + '" data-br-total="' + Number(total) + '"><i style="width:' + (Math.max(0, Math.min(1, ratio)) * 100).toFixed(1) + '%"></i></div>';
  }
  /* The newborn / the fused creature: its art in a rarity-coloured frame, then what came with it.
     o: {title, text, creature, chips:[html], items:[item], button} → Promise (resolves when closed) */
  // Run only after fusion succeeds. The existing reward sheet owns all follow-up actions.
  K.fusionShow = function (a,b,child) {
    var n=Math.max(2,Math.min(5,Number(child.star)||2)), sound="fusion_"+n;
    // Times in ms, matched to the downbeat and individual notes in fusion_N.mp3.
    var duration=[4000,6000,8500,12000][n-2],impact=[1650,2950,4500,6400][n-2];
    var notes=[[460,720],[500,900,1350],[550,1000,1450,2150],[600,1100,1600,2100,3400]][n-2];
    var finale=notes[n-1],hue=["#60e9ff","#c08bff","#ffc953","#ff8154"][n-2];
    var quiet=window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    return new Promise(function(resolve){
      var ov=document.createElement("section"), cue={}, frame, end, started=false, closed=false;
      ov.className="fu-film";
      ov.style.setProperty("--flame",hue);
      ov.style.backgroundImage="radial-gradient(ellipse,#060a1a66,#030512f5 78%),url("+JSON.stringify(K.asset("img/hub_fusion.jpg"))+")";
      ov.innerHTML='<canvas></canvas><div class="fu-title">تالار ادغام</div><div class="fu-body"><b></b><div dir="ltr"></div></div><button>رد کن</button>';
      var title=ov.querySelector(".fu-title"),body=ov.querySelector(".fu-body"),stars=body.querySelector("div");
      body.querySelector("b").textContent=child.name;
      for(var i=0;i<n;i++) stars.appendChild(document.createElement("span")).textContent="★";
      var canvas=ov.querySelector("canvas"),g=canvas.getContext("2d");
      if(!g)return resolve();
      var art=[a,b,child].map(function(c){
        var img=new Image();img.src=K.sized(c.img,"m");return img;
      });
      var w,h,size;
      function resize(){
        w=ov.clientWidth;h=ov.clientHeight;size=Math.min(w,h*.64,560);
        var ratio=Math.min(2,window.devicePixelRatio||1);
        canvas.width=w*ratio;canvas.height=h*ratio;g.setTransform(ratio,0,0,ratio,0,0);
      }
      function close(){
        if(closed)return;
        closed=cue.closed=true;
        if(intro){intro.closed=true;if(intro.fade)intro.fade();}
        if(cue.fade)cue.fade();
        clearTimeout(end);cancelAnimationFrame(frame);
        window.removeEventListener("resize",resize);
        ov.remove();resolve();
      }
      ov.querySelector("button").onclick=close;
      document.body.appendChild(ov);resize();window.addEventListener("resize",resize);
      var colors=["#47eaff","#ff649b"], tau=Math.PI*2;
      function clamp(x){return Math.max(0,Math.min(1,x));}
      function glow(x,y,r,color,alpha){
        if(r<=0)return;
        var grad=g.createRadialGradient(x,y,0,x,y,r);
        grad.addColorStop(0,color);grad.addColorStop(1,color+"00");
        g.globalAlpha=clamp(alpha);g.fillStyle=grad;g.fillRect(x-r,y-r,r*2,r*2);
      }
      // Build soft, irregular edges and a breakup map from the actual artwork.
      var layers=[], dust=[];
      function prepare(img,index){
        if(!img.naturalWidth){img.onload=function(){if(!closed)prepare(img,index);};return;}
        var plate=document.createElement("canvas"),mask=document.createElement("canvas");
        var N=128,side=640;
        plate.width=side;plate.height=Math.round(side*img.naturalHeight/img.naturalWidth);
        mask.width=mask.height=N;
        var ctx=plate.getContext("2d"),m=mask.getContext("2d"),pixels=m.createImageData(N,N);
        var field=new Float32Array(N*N),edge=new Float32Array(N*N);
        m.drawImage(img,0,0,N,N);
        var sample;
        try{sample=m.getImageData(0,0,N,N).data;}catch(e){sample=null;}
        for(var i=0;i<N*N;i++){
          var u=(i%N)/N,v=Math.floor(i/N)/N;
          var noise=.04*Math.sin(u*19+v*16)+.025*Math.cos(u*43-v*29)+.012*Math.sin(u*113+v*90)+Math.random()*.025;
          edge[i]=clamp(Math.min(u,1-u,v,1-v)*10)*clamp((.51-Math.pow(Math.abs(u-.5),1.6)-Math.pow(Math.abs(v-.5),1.7)+noise)*8);
          field[i]=index===2 ? Math.hypot(u-.5,v-.43)*1.22+noise : .55*(1-v)+.23*Math.abs(u-.5)+noise*2;
          if(index<2&&edge[i]>.4&&Math.random()<.018+n*.004){
            var color=colors[index];
            if(sample&&Math.random()<.7)color="rgb("+sample[i*4]+","+sample[i*4+1]+","+sample[i*4+2]+")";
            dust.push({u:u-.5,v:v-.5,k:index,when:clamp(field[i]),color:color,seed:Math.random()});
          }
        }
        if(index===2)traceChild(img,sample,N,edge);
        layers[index]=function(x,y,width,tilt,phase,alpha){
          var height=width*plate.height/side;
          for(var i=0;i<N*N;i++){
            var f=index===2 ? phase-field[i] : field[i]-phase;
            pixels.data[4*i+3]=255*edge[i]*clamp(f*12+.5);
          }
          m.putImageData(pixels,0,0);
          ctx.globalCompositeOperation="source-over";ctx.drawImage(img,0,0,side,plate.height);
          ctx.globalCompositeOperation="destination-in";ctx.drawImage(mask,0,0,side,plate.height);
          g.save();g.translate(x,y);g.rotate(tilt);g.globalAlpha=alpha;
          if(index===1)g.scale(-1,1);
          g.drawImage(plate,-width/2,-height/2,width,height);g.restore();
        };
      }
      // Sample bright contours on the result; each half inherits one parent's texture.
      var scales=[];
      function traceChild(img,pixels,N,edge){
        if(!pixels)return;
        for(var y=3;y<N-3;y+=2)for(var x=3;x<N-3;x+=2){
          var i=y*N+x,j=i*4;
          var contrast=Math.abs(pixels[j-8]-pixels[j+8])+Math.abs(pixels[j-N*8]-pixels[j+N*8]);
          if(edge[i]<.36||contrast<54||Math.random()>.52)continue;
          var k=x<N/2?0:1;
          scales.push({k:k,x:x/N-.5,y:(y/N-.5)*img.naturalHeight/img.naturalWidth,
            start:.03+.27*Math.random()+.13*y/N,spin:Math.random()*1.8,
            sx:.13+Math.random()*.7,sy:.12+Math.random()*.73,depth:Math.random()});
        }
      }
      function weave(t,u){
        var intensity=Math.sin(Math.PI*u),formed=clamp((u-.39)/.56);
        if(formed&&layers[2]){
          g.globalCompositeOperation="source-over";
          layers[2](0,0,size*(.58+.33*formed),0,formed*.83,.83*formed);
        }
        // Two streams wind around the same vertical axis, crossing in front and behind.
        g.globalCompositeOperation="lighter";
        for(var side=0;side<2;side++){
          for(var j=0;j<76;j++){
            var f=j/76,a=f*tau*1.65+t*.004+side*Math.PI;
            var z=Math.cos(a),r=size*(.1+.22*Math.sin(Math.PI*f))*(1-formed*.76);
            var x=Math.sin(a)*r,y=(f-.5)*size*.9;
            g.globalAlpha=clamp(intensity*(.52+.42*z)*Math.sin(f*Math.PI));
            g.lineWidth=1.7+z;g.strokeStyle=colors[side];
            g.beginPath();g.moveTo(x,y);g.lineTo(Math.sin(a+.16)*r,y+size*.014);g.stroke();
            if(j%4===0)glow(x,y,size*.043,colors[side],g.globalAlpha*.42);
          }
        }
        g.globalCompositeOperation="source-over";
        scales.forEach(function(s){
          var v=clamp((u-s.start)/(.86-s.start+s.depth*.12));
          if(!v)return;
          var side=s.k?1:-1,img=art[s.k],ease=v*v*(3-2*v),flight=Math.sin(v*Math.PI);
          if(!img.naturalWidth)return;
          var angle=s.spin+v*tau*1.1,depth=Math.cos(angle)*flight;
          var x=side*(.29+(s.sx-.5)*.51)*(1-ease)+side*Math.sin(angle)*flight*.24+s.x*ease*.91;
          var y=(s.sy-.5)*.62*(1-ease)+s.y*ease*.91+flight*(s.depth-.5)*.42;
          var w=size*(.009+.021*s.depth+.012*depth)*(1-.68*ease);
          g.save();g.translate(x*size,y*size);g.rotate(angle+Math.PI*s.k);
          g.globalAlpha=clamp(v*6)*(.65+.3*depth);
          g.drawImage(img,s.sx*img.width,s.sy*img.height,img.width*.055,img.height*.025,-w,-w*.44,2*w,w*.88);
          g.globalAlpha=clamp(v*5)*(.5+.4*ease);g.fillStyle=ease>.86?"#ffe9af":colors[s.k];
          g.fillRect(-w,-w*.44,2*w,.85);g.restore();
        });
        g.globalCompositeOperation="lighter";
      }
      function streams(t,u){
        g.globalCompositeOperation="lighter";
        var strength=.46*Math.sin(Math.PI*u);
        for(var k=0;k<2;k++){
          var sign=k?1:-1;
          for(var j=0;j<3+n;j++){
            g.beginPath();
            for(var i=0;i<=36;i++){
              var f=i/36,spiral=f*7+t*.006+j*.13;
              var x=sign*size*((1-f)*.32+Math.sin(spiral)*.12*Math.sin(f*Math.PI));
              var y=size*((1-f)*(.26-j*.018)+sign*Math.cos(spiral)*.23*Math.sin(f*Math.PI));
              if(!i)g.moveTo(x,y);else g.lineTo(x,y);
            }
            g.globalAlpha=strength*(j===0 ? .85:.22);g.lineWidth=j===0?1.4:2+j*.6;g.strokeStyle=colors[k];g.stroke();
          }
        }
        dust.forEach(function(d){
          var sign=d.k?1:-1,z=clamp((u-d.when*.55)/.54);
          if(!z||z===1)return;
          var spin=z*tau*1.17+d.seed*1.7;
          var x0=sign*(.245-d.u*.85),y0=d.v*.75;
          var r=Math.sin(z*Math.PI)*(.1+d.seed*.19);
          var x=size*(x0*(1-z)+sign*Math.sin(spin)*r);
          var y=size*(y0*(1-z)+sign*Math.cos(spin)*r);
          g.globalAlpha=Math.sin(Math.PI*z)*.46;
          g.lineWidth=.55+d.seed*1.65;g.strokeStyle=d.color;
          g.beginPath();g.moveTo(x,y);
          g.lineTo(x-sign*Math.cos(spin)*r*size*.14-x*.048,y+sign*Math.sin(spin)*r*size*.14-y*.048);g.stroke();
        });
      }
      var start,burst=false,count=0;
      var goal=[2,3,5,8][n-2],gate=[1200,2400,3800,5600][n-2];
      var hits=0,streak=0,previous=-Infinity,release=null,intro={},pulses=[];
      var prompt=document.createElement("div");
      prompt.className="fu-taps";
      prompt.innerHTML='<strong></strong><div></div>';
      var label=prompt.firstChild,tracks=prompt.lastChild;
      for(var i=0;i<goal;i++)tracks.appendChild(document.createElement("i"));
      canvas.tabIndex=0;canvas.setAttribute("role","button");
      function hint(){
        label.textContent=hits===goal ? "انرژی کامل شد!" : (n>=4?"سریع بزن":"روی کایجو بزن")+" · "+(goal-hits)+" ضربه";
        canvas.setAttribute("aria-label",label.textContent);
      }
      hint();
      function strike(){
        var now=performance.now();
        if(!started||closed||hits>=goal||now-previous<55)return;
        streak=now-previous<340?streak+1:1;
        previous=now;
        tracks.children[hits++].className="lit";
        hint();
        pulses.push({time:now,force:.48+.32*hits/goal+.04*streak,side:hits%2?1:-1});
        K.sfx("strike_"+(hits%3),0,.87+hits/goal*.38);
        K.haptic(hits===goal?"ok":"hit");
      }
      canvas.onclick=strike;
      canvas.onkeydown=function(ev){if(ev.key===" "||ev.key==="Enter"){ev.preventDefault();if(!ev.repeat)strike();}};
      function flare(age,force,side){
        if(age<0||age>410)return;
        var u=age/410,r=size*(.06+.55*(1-Math.pow(1-u,3)));
        g.globalCompositeOperation="lighter";
        glow(0,0,size*.38,hue,(1-u)*(1-u)*force*.48);
        g.rotate(side*.76);
        g.strokeStyle=side>0?colors[0]:colors[1];
        g.globalAlpha=clamp(force*(1-u));g.lineWidth=2+force;
        g.beginPath();g.moveTo(-r,.15*r);g.quadraticCurveTo(0,-.17*r,r,.08*r);g.stroke();
        g.rotate(-side*.76);
        for(var j=0;j<7*n;j++){
          var a=j*2.4+side,dist=r*(.45+(j%8)*.1);
          g.lineWidth=1+j%2;g.strokeStyle=j%3?hue:"#fff9d8";
          g.beginPath();g.moveTo(Math.cos(a)*dist,Math.sin(a)*dist);
          g.lineTo(Math.cos(a)*dist*1.22,Math.sin(a)*dist*1.22);g.stroke();
        }
      }
      function draw(now){
        if(closed)return;
        if(start==null)start=now;
        if(!quiet&&release===null&&hits===goal&&now-start>=gate){
          release=now;prompt.remove();
          intro.closed=true;if(intro.fade)intro.fade();
          K.sfx(sound,0,1,cue);
          end=setTimeout(close,duration-gate);
        }
        var t=quiet?duration:release===null?Math.min(gate,now-start):gate+now-release;
        var dt=t-impact,p=clamp((t-600)/(impact-600)),q=p*p;
        g.clearRect(0,0,w,h);g.save();g.translate(w/2,h*.45);
        if(!quiet&&now-previous<180){
          var kick=(1-(now-previous)/180)*(n+streak);
          g.translate(Math.sin(now*.16)*kick,Math.cos(now*.12)*kick*.6);
        }
        if(dt>=0&&!burst){
          burst=true;title.textContent="ادغام موفق";K.haptic("ok");
          body.classList.add("on");
        }
        if(dt>=0&&dt<350)g.translate(Math.sin(dt*.11)*n*2*(1-dt/350),Math.cos(dt*.15)*n);
        g.globalCompositeOperation="lighter";
        glow(0,0,size*.79,hue,.13+q*.28);
        for(var j=0;j<14*n;j++){
          var angle=j*2.4+t*.00024,rad=size*(.28+(j%17)/30);
          g.fillStyle=j%3?hue:"#ffffff";g.globalAlpha=.48+.37*Math.sin(t*.004+j);
          g.fillRect(Math.cos(angle)*rad,Math.sin(angle)*rad*1.45,1+j%3,1+j%3);
        }
        if(dt<0){
          var u=clamp((t-710)/(impact-710-(n===5?530:0))),pull=u*u*u;
          var tension=clamp((t-640)/800)*(1-pull);
          if(n>=3){
            for(var i=0;i<30*n;i++){
              var phase=(t*.00048+i*.618+q*.85)%1;
              var r=size*(1-phase)*.82,theta=i*2.4+phase*3.2;
              g.globalAlpha=tension*phase;g.strokeStyle=colors[i%2];g.lineWidth=.6+i%3;
              g.beginPath();g.moveTo(r*Math.cos(theta),r*Math.sin(theta));
              g.lineTo(r*1.12*Math.cos(theta-.08),r*1.12*Math.sin(theta-.08));g.stroke();
            }
          }
          if(n>=4 && t>650 && t<impact-650){
            var beat=1-((t-650)%400)/400;
            var gap=size*(.24-.2*pull);
            g.strokeStyle="#fff6ca";g.globalAlpha=beat*beat*.85;g.lineWidth=1.6;
            g.beginPath();g.moveTo(-gap,0);
            for(var i=1;i<20;i++)g.lineTo(gap*(i*.1-1),size*.075*Math.sin(i*i+Math.floor(t/58)));
            g.lineTo(gap,0);g.stroke();
            glow(0,0,size*.35,hue,beat*.55);
          }
          for(var k=0;k<2;k++){
            var sign=k?1:-1,enter=clamp((t-k*175)/440);
            var x=sign*size*(.246+.1*Math.sin(u*Math.PI)-.17*pull+.7*Math.pow(1-enter,3));
            var y=sign*size*(.034+.17*Math.sin(u*tau)+.04*tension*Math.sin(t*.005))*(1-pull);
            glow(x,y,size*.56,colors[k],.38*enter);
            g.globalCompositeOperation="source-over";
            if(layers[k])layers[k](x,y,size*(.82+.08*u),-sign*(.14+u*.36),u*.87-.12,enter);
            g.globalCompositeOperation="lighter";
          }
          streams(t,u);
          weave(t,u);
          glow(0,0,size*(.04+.14*pull),"#ffebc5",u*u*.4);
          if(n===5 && dt>-670){
            var collapse=clamp((dt+670)/440);
            g.globalCompositeOperation="source-over";g.globalAlpha=collapse*.96;
            g.fillStyle="#040310";g.fillRect(-w/2,-h/2,w,h);
            glow(0,0,size*(.23-.2*collapse),"#ffeabc",1);
            glow(0,0,size*.065,"#ffffff",clamp((dt+220)/220));
          }
        }else{
          var after=dt-finale,shock=n>=4?Math.pow(1-clamp(after/1050),2)*(after>=0?1:0):0;
          if(shock)g.translate(Math.sin(after*.09)*shock*n,Math.cos(after*.12)*shock*n);
          var bloom=clamp(dt/760);
          // Project light through the newly formed figure.
          for(var i=0;i<34;i++){
            var a=i*2.399+t*.00017,span=.009+.037*Math.sin(i*9)**2;
            var radius=size*(.66+.23*Math.sin(i*81+t*.001));
            g.globalAlpha=(.07+.15*shock+.25*(1-bloom))*(.64+.35*Math.sin(i+t*.004));
            g.fillStyle=i%2?hue:"#fff3b7";
            g.beginPath();g.moveTo(0,0);g.lineTo(Math.cos(a)*radius,Math.sin(a)*radius);
            g.lineTo(Math.cos(a+span)*radius,Math.sin(a+span)*radius);g.closePath();g.fill();
          }
          // Both streams fan out from the impact, settling into the newborn silhouette.
          dust.forEach(function(d){
            var v=clamp((dt-d.seed*135)/580);
            if(!v||v===1)return;
            var targetX=d.u*size*1.25,targetY=d.v*size*.93;
            g.globalAlpha=Math.sin(v*Math.PI)*.82;g.strokeStyle=d.color;g.lineWidth=.65+d.seed*1.4;
            g.beginPath();g.moveTo(targetX*v,targetY*v);
            g.lineTo(targetX*v*1.1,targetY*v*1.1);g.stroke();
          });
          g.globalCompositeOperation="source-over";
          if(layers[2])layers[2](0,0,size*(1.25-.46*Math.exp(-dt/280)+shock*.21),0,.43+bloom,bloom*.45+.55);
          g.globalCompositeOperation="lighter";
          var spread=clamp(dt/1150),ease=1-Math.pow(1-spread,3);
          for(var j=0;j<n*23;j++){
            var ang=j*2.39996,rad=size*(.12+ease*(.28+(j%13)*.049));
            g.globalAlpha=1-spread;g.strokeStyle=j%2?hue:"#fff2bd";g.lineWidth=1+j%4;
            g.beginPath();g.moveTo(rad*Math.cos(ang),rad*Math.sin(ang));g.lineTo(rad*1.15*Math.cos(ang),rad*1.15*Math.sin(ang));g.stroke();
          }
          g.globalCompositeOperation="source-over";
          glow(0,0,size*.88,"#fff9e6",1-dt/520);
          while(count<n&&dt>=notes[count]){
            stars.children[count++].className="lit";
            if(count===n && n>=4 && !quiet)K.haptic("ok");
          }
          if(!quiet){
            g.globalCompositeOperation="lighter";
            for(var i=0;i<count;i++){
              var fade=clamp((dt-notes[i])/470);
              if(fade<1)glow((i-(n-1)/2)*size*.092,size*.515,size*.22,hue,.8*(1-fade));
            }
            if(n>=4 && after<0 && after>-700){
              var charge=1+after/700;
              glow(0,0,size*.37,hue,charge*.65);
              g.globalAlpha=charge;g.fillStyle="#fff4cc";
              for(var i=0;i<85;i++){
                var a=i*2.4+charge,dist=size*(1-charge)*(.3+(i%10)*.055);
                g.fillRect(Math.cos(a)*dist,Math.sin(a)*dist,2,3);
              }
            }
            if(shock){
              glow(0,0,size*.79,"#fff5cd",shock*.78);
              for(var i=0;i<n*32;i++){
                var a=i*2.4,r=size*(1-shock)*(.33+(i%19)*.035);
                g.lineWidth=1+i%3;g.globalAlpha=shock;g.strokeStyle=i%3?hue:"#fff5bd";
                g.beginPath();g.moveTo(Math.cos(a)*r,Math.sin(a)*r);
                g.lineTo(Math.cos(a)*r*1.24,Math.sin(a)*r*1.24);g.stroke();
              }
            }
          }
        }
        if(!quiet){
          pulses=pulses.filter(function(hit){return now-hit.time<410;});
          pulses.forEach(function(hit){flare(now-hit.time,hit.force,hit.side);});
          if(n>=4&&dt>0){
            var blows=n===5?10:6,interval=n===5?120:105;
            for(var j=0;j<blows;j++)flare(dt-finale+(blows-j)*interval,(n===5 ? .54:.32)*(1+j/blows),j%2?1:-1);
          }
        }
        g.restore();
        if(!quiet)frame=requestAnimationFrame(draw);
      }
      function begin(){
        if(started||closed)return;
        started=true;
        try { art.forEach(prepare); } catch (e) { close(); return; }
        if(!quiet){
          ov.appendChild(prompt);
          K.sfx("charge_"+n,0,1,intro);
        }
        frame=requestAnimationFrame(draw);
        if(quiet)end=setTimeout(close,1400);
      }
      if(K.preloadSounds)K.preloadSounds([sound,"charge_"+n,"strike_0","strike_1","strike_2"]);
      end=setTimeout(begin,1800);
      Promise.all(art.map(function(img){return img.decode?img.decode().catch(function(){}):null;})).then(function(){
        if(!started){clearTimeout(end);begin();}
      });
    });
  };
  function reveal(o) {
    return new Promise(function (resolve) {
      var c = o.creature;
      K.sheet('<div class="grab"></div><div class="br-reveal ' + c.rarity + '"><div class="br-rays"></div><div class="br-rart"><img src="' + c.img + '&s=l" alt="">' +
        '<span class="el e-' + c.element + '">' + K.ic(K.EL_ICON[c.element] || "atom") + "</span></div>" +
        '<div class="br-rstars">' + K.stars(c.star) + "</div><h3>" + K.esc(o.title) + '</h3><div class="br-rname">' + K.esc(c.name) + "</div>" +
        '<div class="meta">' + K.rarTag(c.rarity) + K.elTag(c.element) + K.tag("سطح " + K.n(c.level)) + (c.power != null ? K.tag(K.n(c.power), "var(--accent)", "power") : "") + "</div>" +
        (o.text ? "<p>" + K.esc(o.text) + "</p>" : "") +
        ((o.chips || []).length ? '<div class="loot"><div class="items">' + o.chips.map(function (h) { return '<span class="it">' + h + "</span>"; }).join("") + "</div></div>" : "") +
        ((o.items || []).length ? '<div class="loot"><div class="cards">' + o.items.map(function (e) { return K.itemTile(e, { tag: "div" }); }).join("") + "</div></div>" : "") + "</div>" +
        '<div class="pad" style="margin-top:16px"><button class="btn primary block" data-close>' + K.esc(o.button || "عالیه") + "</button></div>", { onClose: resolve });
      K.haptic("ok");
    });
  }

  /* one square slot of a pair: a creature's art, or an empty «choose» box */
  function slot(c, act, label) {
    var tag = act ? "button" : "div", attr = act ? ' data-act="' + act + '"' : "";
    if (!c) return "<" + tag + ' class="br-slot empty"' + attr + '><span class="br-plus">' + K.ic("plus") + "</span><span>" + K.esc(label || "") + "</span></" + tag + ">";
    return "<" + tag + ' class="br-slot ' + c.rarity + '"' + attr + '><img src="' + c.img + '" alt=""><span class="br-shade"></span>' +
      '<span class="el e-' + c.element + '">' + K.ic(K.EL_ICON[c.element] || "atom") + "</span>" +
      (act ? '<span class="br-swap">' + K.ic("swap") + "</span>" : "") +
      '<span class="br-cap"><b class="cut">' + K.esc(c.name) + "</b><span>" + K.stars(c.star) + '<span class="num">Lv ' + Number(c.level) + "</span></span></span></" + tag + ">";
  }
  function pair(a, b, icon, actA, actB, labelA, labelB) {
    return '<div class="br-pair">' + slot(a, actA, labelA) + '<span class="br-mid">' + K.ic(icon) + "</span>" + slot(b, actB, labelB) + "</div>";
  }
  function lockedState(d) {
    return K.state("lock", "اول " + d.lab_label + " رو بساز", "این بخش وقتی باز می‌شه که " + d.lab_label + " رو از بخش ساختمون‌ها ساخته باشی.",
      '<button class="btn primary" data-act="base" style="margin-top:16px">' + K.ic("hall") + "رفتن به پایگاه</button>");
  }

  // ═════════════════════════ fusion: the ready pairs ═════════════════════════
  var fFilter = "";
  function blockedWhy(b, d) {
    if (b.reason === "max") return "به سقف " + K.n(d.star_max) + " ستاره رسیده";
    if (b.reason === "lab") return K.esc(d.lab_label) + " هنوز ساخته نشده";
    if (b.reason === "cap") return K.esc(d.lab_label) + " سطح " + K.n(b.need_level) + " می‌خواد (الان " + K.n(d.lab_level) + ")";
    return K.n(b.count - b.free) + " تا از " + K.n(b.count) + " تا مشغولن؛ اول آزادشون کن";
  }
  K.screen("br_fusion", {
    title: "تالار ادغام", tab: "base",
    render: function (root, params, ctx) {
      return K.api.get("breed/fusion/").then(function (d) {
        K.on(root, "base", function () { K.tab("base"); });
        K.on(root, "open", function (el) { K.go("br_fuse", { id: +el.dataset.id, b: +el.dataset.b || 0 }); });
        K.on(root, "blocked", function (el) { K.go("br_fuse", { id: +el.dataset.id }); });
        K.on(root, "filter", function (el) { K.haptic(); fFilter = el.dataset.r; draw(); });
        if (!d.built) { root.innerHTML = lockedState(d); return; }
        function draw() {
          var present = K.meta.rarity_order.filter(function (r) { return d.pairs.some(function (p) { return p.rarity === r; }); });
          if (fFilter && present.indexOf(fFilter) < 0) fFilter = "";
          var shown = d.pairs.filter(function (p) { return !fFilter || p.rarity === fFilter; }).sort(function (x, y) { return x.star - y.star || (x.name < y.name ? -1 : 1); });
          var html = '<div class="panel pad br-head"><span class="ico-box lg" style="color:var(--accent-2)">' + K.ic("merge") + '</span><div class="grow"><div class="b">سقف ستاره‌ی فعلی تو</div>' +
            '<div class="br-cap-stars">' + K.stars(d.cap) + '<span class="muted sm">' + K.esc(d.lab_label) + " سطح " + K.n(d.lab_level) + "</span></div></div></div>" +
            '<div class="callout mt">' + K.ic("info") + "<span>دو هیولای <b>هم‌نام، هم‌نایابی و هم‌ستاره</b> یکی می‌شن و یه ستاره بالاتر می‌رن. اول دو تا 1 ستاره رو 2 ستاره کن، بعد دو تا 2 ستاره رو 3 ستاره… (5 ستاره = 16 تا 1 ستاره).</span></div>";
          if (!d.pairs.length) {
            html += K.state("merge", "الان جفت آماده‌ای نداری", "برای هر ادغام دو تای دقیقاً یکسان (نام، نایابی و ستاره) لازم داری. از باکس‌ها یا غار هیولای بیشتری بگیر.");
          } else {
            html += '<div class="h2">' + K.ic("check") + "آماده‌ی ادغام</div>";
            if (present.length > 1) html += '<div class="row"><button class="chip ' + (fFilter ? "" : "on") + '" data-act="filter" data-r="">همه</button>' + present.slice().reverse().map(function (r) {
              return '<button class="chip ' + (fFilter === r ? "on" : "c-" + r) + '" data-act="filter" data-r="' + r + '">' + K.ic("gem") + K.esc(K.rarLabel(r)) + ' <span class="num">(' + d.pairs.filter(function (p) { return p.rarity === r; }).length + ")</span></button>"; }).join("") + "</div>";
            var last = 0;
            shown.forEach(function (p) {
              if (p.star !== last) { last = p.star; html += '<div class="br-step">' + K.stars(p.star) + K.ic("chevron") + K.stars(p.star + 1) + "</div>"; }
              html += '<button class="panel br-fcard ' + p.rarity + '" data-act="open" data-id="' + p.a.id + '" data-b="' + p.b.id + '">' +
                '<span class="br-duo"><img loading="lazy" decoding="async" src="' + p.a.img + '" alt=""><img loading="lazy" decoding="async" src="' + p.b.img + '" alt=""></span>' +
                '<span class="grow"><span class="b cut" style="display:block">' + K.esc(p.name) + (p.count > 2 ? ' <span class="muted sm num">+' + (p.count - 2) + "</span>" : "") + "</span>" +
                '<span class="sm c-' + p.rarity + '">' + K.esc(K.rarLabel(p.rarity)) + '</span> <span class="sm muted">' + K.n(p.count) + " تا داری</span></span>" +
                '<span class="br-cost ' + (p.enough ? "t-coin" : "t-bad") + '">' + K.ic("coin") + K.short(p.cost) + '</span><span class="faint">' + K.ic("chevron") + "</span></button>";
            });
          }
          if (d.blocked.length) {
            html += '<div class="h2">' + K.ic("lock") + 'فعلاً نمی‌شه</div><div class="panel list">' + d.blocked.map(function (b) {
              return '<button data-act="blocked" data-id="' + b.sample.id + '"><img class="th" loading="lazy" decoding="async" src="' + b.sample.img + '" alt=""><span class="t">' + K.esc(b.name) + " " + K.stars(b.star) +
                "<small>" + blockedWhy(b, d) + '</small></span><span class="chev">' + K.ic("chevron") + "</span></button>";
            }).join("") + "</div>";
          }
          root.innerHTML = html;
        }
        draw();
      });
    }
  });

  // ═════════════════════════ fusion: one creature ═════════════════════════
  function checkRow(ok, text, sub) {
    return '<div style="color:' + (ok ? "var(--good)" : "var(--bad)") + '"><span class="ic">' + K.ic(ok ? "check" : "close") + '</span><span class="t">' + text + (sub ? "<small>" + sub + "</small>" : "") + "</span></div>";
  }
  K.screen("br_fuse", {
    title: "ادغام", tab: "base",
    render: function (root, params, ctx) {
      return K.api.get("breed/fusion/pair/?id=" + encodeURIComponent(params.id)).then(function (d) {
        var c = d.creature, free = d.partners.filter(function (p) { return !p.busy; });
        K.on(root, "base", function () { K.tab("base"); });
        if (!d.built) { root.innerHTML = lockedState(d); return; }
        if (d.at_max) {
          root.innerHTML = '<div class="br-pair one">' + slot(c, "", "") + "</div>" +
            K.state("trophy", "به سقف " + d.star_max + " ستاره رسیده", "این قوی‌ترین فرم ممکنه؛ دیگه نیازی به ادغام نداره. روی ارتقای اعضا و تجهیزاتش تمرکز کن.");
          return;
        }
        var chosen = free.filter(function (p) { return p.id === params.b; })[0] || free[0] || null;
        function nextStep() {
          if (d.ready && chosen) return ["good", "check", "همه‌چیز آماده‌ست! دکمه‌ی «ادغام کن» رو بزن."];
          if (d.at_cap) return ["warn", "warn", "قدم بعدی: " + K.esc(d.lab_label) + " رو به سطح " + K.n(d.next_star) + " ارتقا بده (الان سطح " + K.n(d.lab_level) + ")."];
          if (d.self_busy) return ["warn", "warn", "این هیولا الان مشغوله (" + K.esc(d.self_why) + "). اول آزادش کن."];
          if (!d.partner_count) return ["warn", "warn", "قدم بعدی: یه «" + K.esc(d.species) + "» دیگه با همین نایابی و همین ستاره پیدا کن (از باکس یا غار هیولا)." + (d.partners.length ? " جفت‌هایی که داری الان مشغولن." : "")];
          return ["warn", "warn", "قدم بعدی: " + K.n(d.missing_gold) + " طلای دیگه جمع کن."];
        }
        function draw() {
          var st = nextStep(), canPick = d.partners.length > 0;
          var mixed = chosen && chosen.element !== c.element;
          root.innerHTML = pair(c, chosen, "merge", "", canPick ? "pick" : "", "", canPick ? "انتخاب جفت" : "جفتی نداری") +
            '<div class="br-result"><span class="muted sm">نتیجه</span><b class="cut">' + K.esc(d.species) + "</b>" + K.stars(d.star) + K.ic("chevron") + K.stars(d.next_star) + "</div>" +
            '<div class="callout ' + st[0] + ' mt">' + K.ic(st[1]) + "<span>" + st[2] + "</span></div>" +
            '<div class="h2">' + K.ic("list") + 'شرایط این ارتقا</div><div class="panel list">' +
            checkRow(d.built, K.esc(d.lab_label) + " ساخته شده") +
            checkRow(!d.at_cap, K.esc(d.lab_label) + " سطح " + K.n(d.next_star) + " یا بالاتر", "الان سطح " + K.n(d.lab_level) + " · سقف ستاره " + K.n(d.cap)) +
            checkRow(d.partner_count > 0, "یه هیولای هم‌نوع، هم‌رده و هم‌ستاره‌ی آزاد", d.partner_count ? K.n(d.partner_count) + " تا آماده داری" : (d.partners.length ? "همه‌شون مشغولن" : "نداری")) +
            checkRow(d.gold_ok, "طلای کافی: " + K.n(d.cost), "داری: " + K.n(d.coins)) + "</div>" +
            '<div class="h2">' + K.ic("info") + 'چی می‌مونه، چی می‌ره</div><div class="panel list br-facts">' +
            '<div style="color:var(--bad)"><span class="ic">' + K.ic("flame") + '</span><span class="t">هر دو هیولا برای همیشه حذف می‌شن<small>و یه «' + K.esc(d.species) + "» " + K.n(d.next_star) + " ستاره ساخته می‌شه که هیولای فعالت می‌شه.</small></span></div>" +
            '<div style="color:var(--good)"><span class="ic">' + K.ic("xp") + '</span><span class="t">سطحِ والدِ قوی‌تر و بهترین اعضای هر دو<small>هیولای جدید این‌ها رو می‌گیره و XP دو والد جمع می‌شه.</small></span></div>' +
            (mixed ? '<div style="color:var(--warn)"><span class="ic">' + K.ic("atom") + '</span><span class="t">عنصرش تصادفیه<small>' + K.esc(K.elLabel(c.element)) + " یا " + K.esc(K.elLabel(chosen.element)) + "؛ عنصرِ یکی از دو والد.</small></span></div>" : "") +
            '<div style="color:var(--accent)"><span class="ic">' + K.ic("chest") + '</span><span class="t">تجهیزات قوی‌تر روی بچه می‌مونه<small>اگه هر دو والد توی یه اسلات تجهیز داشته باشن، قوی‌تره می‌مونه و ضعیف‌تر به انبار برمی‌گرده. هیچ تجهیزی پاک نمی‌شه.</small></span></div>' +
            '<div style="color:var(--coin)"><span class="ic">' + K.ic("coin") + '</span><span class="t">هزینه</span><span class="v">' + K.n(d.cost) + " طلا</span></div></div>" +
            (d.at_cap ? '<button class="btn ghost block mt" data-act="base">' + K.ic("hall") + "رفتن به پایگاه</button>" : "") +
            '<div class="br-foot"><button class="btn primary lg block" data-act="fuse"' + (d.ready && chosen ? "" : " disabled") + ">" + K.ic("merge") + 'ادغام کن<span class="cost">' + K.ic("coin") + K.short(d.cost) + "</span></button></div>";
        }
        draw();
        K.on(root, "pick", function () {
          var ids = {}, why = {};
          d.partners.forEach(function (p) { ids[p.id] = 1; if (p.busy) why[p.id] = "مشغوله (" + p.why + ")؛ اول آزادش کن."; });
          K.pickCreature({ title: "جفتِ " + c.name, sub: "هم‌نوع و هم‌ستاره‌ان، پس ادغامشون حتماً جواب می‌ده.",
            filter: function (x) { return !!ids[x.id]; }, disabled: function (x) { return why[x.id] || ""; },
            empty: "هیولای هم‌نوع و هم‌ستاره‌ی دیگه‌ای نداری." }).then(function (x) {
            if (!x || !ctx.alive()) return;
            params.b = x.id; chosen = free.filter(function (p) { return p.id === x.id; })[0] || chosen; draw();
          });
        });
        K.on(root, "fuse", function (el) {
          if (!chosen) return;
          K.confirm({ title: "تأیید ادغام", danger: true, icon: "merge", ok: "ادغام کن", cancel: "بی‌خیال",
            html: "<p>«" + K.esc(c.name) + "» و «" + K.esc(chosen.name) + "» <b>برای همیشه حذف می‌شن</b> و یه «" + K.esc(d.species) + "» " + K.n(d.next_star) + " ستاره ساخته می‌شه.</p>" +
              '<div class="items"><span class="it t-coin">' + K.ic("coin") + '<span style="color:var(--text)">' + K.n(d.cost) + " طلا</span></span></div>" }).then(function (yes) {
            if (!yes) return;
            var partner = chosen;
            K.api.post("breed/fusion/do/", { a: c.id, b: partner.id }, el).then(function (r) {
              K.invalidate("profile/creatures/", "profile/equipment/");
              var extra = [];
              r.missions.forEach(function (m) {
                extra.push(K.ic("flag") + "مأموریت" + (m.weekly ? " هفتگی" : "") + " «" + K.esc(m.label) + "»");
                (m.extras || []).forEach(function (x) { extra.push(K.ic("gift") + K.esc(x)); });
              });
              var sum = { coins: 0, dna: 0, diamonds: 0 };
              r.missions.forEach(function (m) { sum.coins += m.coins || 0; sum.dna += m.dna || 0; sum.diamonds += m.diamonds || 0; });
              var chips = extra.slice();
              if (sum.coins || sum.dna || sum.diamonds) chips.unshift(K.amounts(sum));
              var kept = r.kept || [], returned = r.returned || [];
              var gearTxt = "";
              if (kept.length) gearTxt += " · تجهیزات روی بچه موند";
              if (returned.length) gearTxt += " · " + returned.length + " تجهیز ضعیف‌تر برگشت به انبار";
              return K.fusionShow(c, partner, r.child).then(function () {
                return reveal({ title: "ادغام موفق بود!", creature: r.child, chips: chips, items: kept,
                  text: "والدین سوزانده شدن و یه هیولای " + r.child.star + " ستاره متولد شد" + gearTxt + "." });
              }).then(function () {
                if (!ctx.alive()) return;
                K.back();
                if (params.from === "creature") K.replace("creature", { id: r.child.id });
              });
            }).catch(noop);
          });
        });
      });
    }
  });

  // ═════════════════════════ the cave ═════════════════════════
  /* The tile's badge is server-side (api `badges` → K.badges.cave, refreshed with the profile); after an
     action here the number is corrected at once so the hub is right the moment the player goes back. */
  function setBadge(n) { if (K.badges) K.badges.cave = Number(n) || 0; }
  function countReady(d) {
    return d.jobs.filter(function (j) { return j.ready; }).length + d.eggs.filter(function (e) { return e.ready; }).length;
  }

  function guideSheet(r) {
    function sec(icon, title, lines) {
      return '<div class="h2">' + K.ic(icon) + title + '</div><div class="panel pad br-guide">' + lines.map(function (l) { return "<p>" + l + "</p>"; }).join("") + "</div>";
    }
    var gaps = r.gap_pct.map(function (g) { return K.n(g.gap) + " رده فاصله " + pct(g.pct); }).join("، ");
    var half = r.half_elements.map(function (e) { return K.esc(K.elLabel(e)); }).join(" یا ");
    K.sheet('<div class="grab"></div><div class="pad"><div class="ttl" style="font-size:18px">راهنمای غار هیولا</div>' +
      sec("egg", "فرایند", ["دو هیولای آزاد رو می‌فرستی توی غار. اول جفت‌گیری می‌کنن، بعد یه تخم می‌ذارن و آزاد می‌شن؛ تخم جدا رشد می‌کنه تا سر باز کنه."]) +
      sec("gem", "رده‌ی تخم", ["رده‌ی نوزاد هیچ‌وقت از والدین بالاتر نمی‌ره.",
        "والدین هم‌رده: " + pct(r.same_top_pct) + " همون رده، " + pct(100 - r.same_top_pct) + " یه رده پایین‌تر.",
        "والدین متفاوت‌رده، شانس رده‌ی بالاتر: " + gaps + "؛ وگرنه رده‌ی پایین‌تر.",
        "نوزاد " + half + ": شانس رده‌ی بالاتر " + (r.half_factor === 0.5 ? "نصف" : "×" + r.half_factor) + " می‌شه.",
        "نژاد نوزاد: تصادفی، نژاد یکی از دو والد."]) +
      sec("clock", "زمان و ظرفیت", ["جفت‌گیری: " + K.n(r.mating_hours[0]) + " تا " + K.n(r.mating_hours[1]) + " ساعت (بسته به نایابی والدین).",
        "رشد تخم: " + K.dur(r.hatch_minutes[0] * 60) + " تا " + K.dur(r.hatch_minutes[1] * 60) + ".",
        "ظرفیت: 1 جفت همزمان (با اشتراک طلایی 2 جفت)."]) +
      '<div class="h2">' + K.ic("dna") + 'هزینه‌ی دی‌ان‌ای</div><div class="panel kv">' + r.dna.map(function (x) {
        return "<div><span>" + rar(x.a) + " + " + rar(x.b) + '</span><span class="t-dna">' + K.n(x.dna) + "</span></div>"; }).join("") + "</div>" +
      sec("gem", "فوری‌کردن", ["حدود " + K.n(r.gems_per_hour) + " الماس به ازای هر ساعتِ باقی‌مونده؛ هرچی زمان کمتری مونده باشه ارزون‌تره."]) +
      sec("flame", "گرم کردن غار", ["هر بار " + K.n(r.warm_minutes / 60) + " ساعت از زمان جفت‌گیری کم می‌کنه و رایگانه.",
        "روزی " + K.n(r.warm_daily) + " بار، و بین هر دو بار " + K.n(r.warm_gap / 60) + " ساعت فاصله."]) +
      sec("star", "شمارنده‌ی شانس", ["فقط برای والدین هم‌رده: هر بار تخم رده‌ی بالا درنیاد، شمارنده‌ی همون رده یکی پر می‌شه.",
        "وقتی " + K.n(r.pity_misses) + " بار پشت‌هم درنیومد، تخم بعدیِ همون رده حتماً رده‌ی بالا درمیاد.",
        "هر رده شمارنده‌ی خودش رو داره."]) +
      sec("mdust", "پوسته‌ی تخم", ["هر تخمی که بشکنه خاکه‌ی فلز هم می‌ده: " + r.shell.map(function (x) { return K.esc(K.rarLabel(x.rarity)) + " " + K.n(x.dust); }).join("، ") + "."]) +
      sec("hatch", "نوزاد", ["سطح 1 و 1 ستاره به دنیا میاد و هیچ‌چیزی از تمرین والدین به ارث نمی‌بره.", "لغو جفت‌گیری دی‌ان‌ای رو برنمی‌گردونه."]) +
      '<div style="height:8px"></div></div>');
  }

  /* ── the living cave (owner 2026-12-11: «خیلی زنده و جذاب») ──
     Each pair is a scene: the cave art, embers drifting up, a glow that breathes, both parents
     bobbing at the sides and a ring in the middle that fills while they mate. Below it: the
     «شمارنده‌ی شانس» pips and «گرم کن». Eggs sit in nests; hatching is three taps on a big egg
     (cracks, then light in the newborn's colour leaks out, then it bursts) before the reveal. */
  var RING_C = 2 * Math.PI * 52;
  var GLOW_WORD = { common: "سفید", rare: "آبی", epic: "بنفش", legendary: "طلایی", mythic: "سرخ" };

  function embers(n) {
    var h = "";
    for (var i = 0; i < (n || 14); i++) {
      h += '<i style="--x:' + (4 + Math.random() * 92).toFixed(1) + "%;--d:" + (4.5 + Math.random() * 5).toFixed(1) + "s;--w:-" + (Math.random() * 9).toFixed(1) +
        "s;--s:" + (2 + Math.random() * 3).toFixed(1) + "px;--dx:" + (Math.random() * 40 - 20).toFixed(0) + 'px"></i>';
    }
    return '<div class="cv-embers" aria-hidden="true">' + h + "</div>";
  }
  function firstShell() {
    var shape="M50 4C76 4 94 46 94 76c0 26-19 44-44 44S6 102 6 76C6 46 24 4 50 4z";
    return '<defs><linearGradient id="birthScale" x2="0" y2="1"><stop stop-color="#0b102b"/><stop offset=".68" stop-color="#333861"/><stop offset="1" stop-color="#8672a1"/></linearGradient>' +
      '<pattern id="birthScales" width="16" height="14" patternUnits="userSpaceOnUse"><path d="M0 0H16V14H0Z" fill="#121732"/>' +
      '<path fill="url(#birthScale)" stroke="#0a1126" stroke-width=".75" d="M-8 -3H8Q8 5 0 8Q-8 5-8-3M8-3H24Q24 5 16 8Q8 5 8-3M0 4H16Q16 12 8 15Q0 12 0 4"/></pattern>' +
      '<radialGradient id="birthRim" cx=".35" cy=".29" r=".72"><stop stop-color="#99eaff" stop-opacity=".85"/><stop offset=".4" stop-color="#68abff" stop-opacity=".07"/><stop offset=".8" stop-color="#09051d" stop-opacity=".81"/><stop offset="1" stop-color="#ff8437" stop-opacity=".74"/></radialGradient></defs>' +
      '<path d="'+shape+'" fill="url(#birthScales)"/><path d="'+shape+'" fill="url(#birthRim)" stroke="#ffce88" stroke-width="1"/>' +
      '<path d="M22 104L34 97 31 90 43 86 39 75 50 65 46 54M39 75L30 71 27 64M50 65L63 70 70 66M34 97L48 105 53 114" fill="none" stroke="#ffe49c" stroke-width="1.25" style="filter:drop-shadow(0 0 2px orange)"/>';
  }
  function eggSvg(cls, first) {
    return '<svg class="cv-eggsvg ' + (cls || "") + '" viewBox="0 0 100 124" aria-hidden="true">' +
      (first ? firstShell() : '<defs><radialGradient id="cvEg" cx="36%" cy="28%" r="78%"><stop offset="0" stop-color="#fffaf0"/><stop offset=".55" stop-color="#f0dcb8"/><stop offset="1" stop-color="#b08a5e"/></radialGradient></defs>' +
      '<path d="M50 4C76 4 94 46 94 76c0 26-19 44-44 44S6 102 6 76C6 46 24 4 50 4z" fill="url(#cvEg)"/>' +
      '<g fill="#9c7a52" opacity=".5"><circle cx="34" cy="42" r="4"/><circle cx="63" cy="30" r="2.6"/><circle cx="71" cy="63" r="5"/><circle cx="29" cy="80" r="3.2"/><circle cx="57" cy="94" r="2.4"/><circle cx="47" cy="60" r="2"/></g>' +
      '<ellipse cx="35" cy="34" rx="8" ry="15" fill="#fff" opacity=".4" transform="rotate(-22 35 34)"/>') +
      '<g class="cks" fill="none" stroke="#3a2714" stroke-width="2.8" stroke-linejoin="round" stroke-linecap="round">' +
      '<path class="ck ck1" d="M52 26l-7 11 8 7-7 10"/><path class="ck ck2" d="M46 54l-15 5 5 9-14 6M53 44l14 5-3 10 15 3"/>' +
      '<path class="ck ck3" d="M7 80l13-5 7 8 10-7 8 9 9-8 9 8 10-8 8 6 13-5"/></g></svg>';
  }
  function ring(left, total, inner) {
    var ratio = total > 0 ? Math.max(0, Math.min(1, 1 - left / total)) : 1;
    return '<div class="cv-ring" data-br-left="' + Number(left) + '" data-br-total="' + Number(total) + '"><svg viewBox="0 0 120 120" aria-hidden="true">' +
      '<circle class="rb" cx="60" cy="60" r="52"/><circle class="rf" cx="60" cy="60" r="52" stroke-dasharray="' + RING_C.toFixed(1) + '" stroke-dashoffset="' + (RING_C * (1 - ratio)).toFixed(1) + '"/></svg>' +
      '<div class="in">' + inner + "</div></div>";
  }
  function pityHtml(p) {
    if (!p) return "";
    var pips = "";
    for (var i = 0; i < p.need; i++) pips += '<i class="' + (i < p.count ? "on" : "") + '"></i>';
    return '<div class="cv-pity' + (p.sure ? " sure" : "") + '"><span class="cv-pico">' + K.ic("star") + "</span><span class=\"grow\"><b>شمارنده‌ی شانس " + rar(p.rarity) + "</b><small>" +
      (p.sure ? "تخم بعدیِ " + K.esc(K.rarLabel(p.rarity)) + " حتماً " + K.esc(K.rarLabel(p.rarity)) + " درمیاد!"
        : "هر بار " + K.esc(K.rarLabel(p.rarity)) + " درنیاد یکی پر می‌شه؛ پر که بشه، بعدی تضمینیه") +
      '</small></span><span class="cv-pips">' + pips + "</span></div>";
  }
  function warmBtn(j, w) {
    var dots = "";
    for (var i = 0; i < w.daily; i++) dots += '<i class="' + (i < w.left ? "on" : "") + '"></i>';
    var dotsHtml = '<span class="cv-dots">' + dots + "</span>";
    if (w.left <= 0) return '<button class="btn block cv-warm off" disabled>' + K.ic("flame") + "<span class=\"grow\">امروز سه بار گرمش کردی<small>فردا دوباره</small></span>" + dotsHtml + "</button>";
    if (w.wait > 0) return '<button class="btn block cv-warm off" disabled>' + K.ic("flame") + '<span class="grow">غار هنوز گرمه<small>دوباره: <span class="timer cv-wt" data-left="' + (w.wait + 1) + '" data-done="الان"></span></small></span>' + dotsHtml + "</button>";
    return '<button class="btn block cv-warm" data-act="warm" data-id="' + j.id + '">' + K.ic("flame") + '<span class="grow">گرم کن<small>' + K.n(w.minutes / 60) + " ساعت زودتر تخم بذارن · رایگان</small></span>" + dotsHtml + "</button>";
  }
  function parentImg(c, side) {
    return '<div class="cv-par ' + side + " " + c.rarity + '"><img src="' + c.img + '" alt=""></div>';
  }
  function jobCard(d, j, i) {
    var num = d.max_jobs > 1 || d.jobs.length > 1 ? " " + K.n(i + 1) : "";
    var sure = j.pity && j.pity.sure;
    var mid = j.ready
      ? '<div class="cv-nest big">' + eggSvg("wob") + '<span class="cv-spk"></span></div>'
      : ring(j.left, j.total, K.ic("heart") + '<span class="timer" data-left="' + (j.left + 1) + '" data-done="تموم شد"></span><small>تا تخم</small>');
    var html = '<div class="panel cv-job" data-job="' + j.id + '"><div class="cv-scene' + (j.ready ? " ready" : "") + (sure ? " sure" : "") + '"' + (d.img ? ' style="background-image:url(\'' + d.img + '&s=l\')"' : "") + ">" +
      '<div class="cv-glow"></div>' + embers() + parentImg(j.a, "a") + parentImg(j.b, "b") + mid +
      '<span class="cv-tag">' + K.ic(j.ready ? "check" : "heart") + (j.ready ? "تخم آماده‌ست" : "جفت‌گیری" + num) + "</span></div>" +
      '<div class="cv-body"><div class="cv-names"><b class="cut c-' + j.a.rarity + '">' + K.esc(j.a.name) + "</b>" + K.ic("heart") + '<b class="cut c-' + j.b.rarity + '">' + K.esc(j.b.name) + "</b></div>" +
      pityHtml(j.pity);
    if (j.ready) html += '<button class="btn good lg block mt" data-act="lay" data-id="' + j.id + '">' + K.ic("egg") + "تخم رو بردار و آزادشون کن</button>";
    else html += warmBtn(j, d.warm) + '<div class="cv-acts"><button class="btn" data-act="rush" data-id="' + j.id + '" data-price="' + j.finish_price + '">' + K.ic("bolt") + 'فوری‌کن<span class="cost t-diamond">' + K.ic("diamond") + K.n(j.finish_price) + "</span></button>" +
      '<button class="btn ghost t-bad" data-act="cancel" data-id="' + j.id + '">' + K.ic("close") + "لغو</button></div>";
    return html + "</div></div>";
  }
  function emptyCard(d) {
    var can = d.free_count >= 2;
    return '<button class="panel cv-job cv-empty"' + (can ? ' data-act="new"' : " disabled") + '><div class="cv-scene"' + (d.img ? ' style="background-image:url(\'' + d.img + '&s=l\')"' : "") + ">" +
      '<div class="cv-glow"></div>' + embers(10) + '<div class="cv-nest">' + '<span class="cv-plus">' + K.ic(can ? "plus" : "lock") + "</span></div></div>" +
      '<div class="cv-body center"><b>' + (can ? (d.jobs.length ? "جفت بعدی رو بفرست غار" : "یه جفت بفرست غار") : "دو هیولای آزاد لازم داری") + "</b><small class=\"muted\">" +
      (can ? K.n(d.free_count) + " هیولای آزاد داری · تخم اسرارآمیز بگیر" : "هیولای فعال و هیولاهایی که سر کارن حساب نمی‌شن") + "</small></div></button>";
  }
  function nestTile(e, i) {
    return '<div class="cv-nt' + (e.ready ? " ready" : "") + (e.sure ? " sure" : "") + '">' + (e.sure ? '<span class="cv-sure">' + K.ic("star") + "تضمینی</span>" : "") +
      '<div class="cv-eggbox">' + eggSvg(e.ready ? "wob" : "") + (e.ready ? '<span class="cv-spk"></span>' : "") + "</div>" +
      '<b>تخم <span class="num">' + K.n(i + 1) + "</span></b>" +
      (e.ready ? '<span class="sm t-good">آماده‌ی شکستن!</span><button class="btn good sm" data-act="hatch" data-id="' + e.id + '">' + K.ic("hatch") + "بشکنش</button>"
        : '<span class="sm"><span class="timer" data-left="' + (e.left + 1) + '"></span></span>' + bar(e.left, e.total, "gold") +
          '<button class="btn sm" data-act="egg-rush" data-id="' + e.id + '" data-price="' + e.finish_price + '">' + K.ic("bolt") + '<span class="cost t-diamond">' + K.ic("diamond") + K.n(e.finish_price) + "</span></button>") + "</div>";
  }

  /* three taps on a big egg → resolves when it bursts (the reveal sheet follows) */
  K.caveBirth = function (child) {
    var tiers = ["common","rare","epic","legendary","mythic"];
    var rank = Math.max(0,tiers.indexOf(child.rarity)), rarity = tiers[rank];
    return K.revealDrops([child], {rank:rank, rarity:rarity, word:GLOW_WORD[rarity], music:"cave_"+rarity});
  };
  /* shared with the Mini App's «اولین تخم» (10_home.js): o = {cls: rarity class, color: css colour
     (overrides the class), word: the light's colour in words, wordCls: its text class, intro: first line} */
  // The opening egg has its own effects. Breeding and reward eggs keep the short sequence.
  // Reuse each jagged cell boundary for both the glowing seam and the broken shell.
  function prepareShell(egg) {
    var shell=egg.querySelector(".birth-shell"), pic=shell.querySelector("img");
    var seeds=[[46,53],[60,45],[38,41],[57,61],[28,59],[70,55],[46,72],[21,40],[58,30],[31,24],[41,12],[60,9],[76,21],[85,40],[91,61],[75,72],[60,82],[39,89],[19,79],[7,65],[6,24],[85,90],[52,99],[16,97],[46,29],[30,71],[70,39]];
    var lines=["","",""], pieces=[];
    seeds.forEach(function(a,i){
      var poly=[[0,0],[100,0],[100,100],[0,100]];
      seeds.forEach(function(b,j){
        if(i===j)return;
        function side(p){return (p[0]-(a[0]+b[0])/2)*(b[0]-a[0])+(p[1]-(a[1]+b[1])/2)*(b[1]-a[1])*1.78;}
        var next=[];
        poly.forEach(function(p,k){
          var q=poly[(k+1)%poly.length],u=side(p),v=side(q);
          if(u<=0)next.push(p);
          if((u<=0)!==(v<=0))next.push([p[0]+(q[0]-p[0])*u/(u-v),p[1]+(q[1]-p[1])*u/(u-v)]);
        });
        poly=next;
      });
      var outline=[];
      poly.forEach(function(p,k){
        var q=poly[(k+1)%poly.length],dx=q[0]-p[0],dy=q[1]-p[1],x=(p[0]+q[0])/2,y=(p[1]+q[1])/2;
        var edge=x<.01||x>99.99||y<.01||y>99.99;
        var sign=Math.abs(dx)>.001?Math.sign(dx):Math.sign(dy);
        var points=[p];
        if(!edge)for(var m=1;m<8;m++){
          var t=m/8,index=sign>0?m:8-m;
          var offset=sign*(.066*Math.sin(x*3+y*5+index*index*2.7)+.035*Math.cos(index+y));
          points.push([p[0]+dx*t-dy*offset,p[1]+dy*t+dx*offset]);
        }
        outline=outline.concat(points);
        if(!edge && sign>0){
          var r=Math.hypot(x-50,y-49);
          lines[r<17?0:r<33?1:2]+="M"+points.concat([q]).map(function(z){return z[0].toFixed(2)+" "+z[1].toFixed(2);}).join("L");
        }
      });
      pieces.push({x:a[0],y:a[1],clip:"polygon("+outline.map(function(p){return p[0].toFixed(2)+"% "+p[1].toFixed(2)+"%";}).join(",")+")"});
    });
    shell.style.setProperty("--skin","url("+JSON.stringify(pic.src)+")");
    shell.insertAdjacentHTML("beforeend",'<div class="shell-light"><svg viewBox="0 0 100 100" preserveAspectRatio="none">'+lines.map(function(d,i){
      return '<path class="seam seam'+(i+1)+'" d="'+d+'"/>';
    }).join("")+'</svg></div>');
    [[46,48,-32],[58,49,61],[36,57,-113],[65,34,32],[44,71,166]].forEach(function(ray,i){
      var beam=document.createElement("i");
      beam.className="shell-beam ray"+(i<2?1:i<4?2:3);
      beam.style.cssText="left:"+ray[0]+"%;top:"+ray[1]+"%;transform:translate(-50%,-100%) rotate("+ray[2]+"deg)";
      shell.appendChild(beam);
    });
    return function(ov){
      var box=shell.getBoundingClientRect();
      pieces.forEach(function(piece){
        var bit=pic.cloneNode(false),dx=piece.x-50,dy=piece.y-50;
        bit.className="shell-piece";
        bit.style.cssText="left:"+box.left+"px;top:"+box.top+"px;width:"+box.width+"px;height:"+box.height+"px;clip-path:"+piece.clip+";transform-origin:"+piece.x+"% "+piece.y+"%";
        ov.appendChild(bit);
        var angle=Math.atan2(dy,dx),speed=box.width*(.85+Math.random()*.85),spin=(Math.random()-.5)*460;
        bit.animate([0,.15,.35,.6,.8,1].map(function(t){
          var travel=speed*t*(1.55-.55*t);
          return {offset:t,opacity:Math.min(1,(1-t)*3),transform:"translate("+Math.cos(angle)*travel+"px,"+(Math.sin(angle)*travel+box.height*(.85*t*t-.45*t))+"px) rotate("+spin*t+"deg) rotateY("+spin*t*1.5+"deg)"};
        }),{duration:540+Math.random()*110,fill:"forwards"});
      });
    };
  }
  function birthImpact(ov, egg, step, birth) {
    var rank = birth ? birth.rank : 3;
    if (document.hidden) return;
    try {
      if (K.tg && K.tg.HapticFeedback) K.tg.HapticFeedback.impactOccurred(rank < 2 ? ["light","medium","medium","heavy"][step-1] : ["medium","heavy","rigid","heavy"][step-1]);
      else if (navigator.vibrate) navigator.vibrate(rank < 2 ? [24,42,60,78][step-1] : [45,75,[90,40,85],130][step-1]);
    } catch (e) { K.haptic("hit"); }
    if (!ov.animate || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    var force = [7,12,17,21][step-1] * (.46 + rank*.18), stage = ov.querySelector(".birth-rock");
    stage.animate([0,-1,.92,-.83,.77,-.69,.55,-.49,.4,-.31,.24,-.15,.08,0].map(function (v,i) {
      return {transform:"translate("+v*force+"px,"+Math.sin(i*2.7)*Math.abs(v)*force*.86+"px) rotate("+v*force*.09+"deg) scale(1.1)"};
    }),{duration:305+step*78});
    if (step < 4) egg.querySelector(".birth-shell").animate([0,1,-.9,.75,-.6,.45,-.3,.15,0].map(function(v){
      return {transform:"translateX("+v*force*.8+"px) rotate("+v*force*.55+"deg)"};
    }),{duration:320+step*75});
    var center=egg.getBoundingClientRect(), x=center.left+center.width/2, y=center.top+center.height/2;
    var count=step===4?12+rank*8:step*(3+rank);
    if (birth && step >= 2 && rank >= 2) {
      for (var j=0;j<rank-1;j++) {
        var arc=document.createElement("i");
        arc.className="cave-arc";
        arc.style.left=x+"px"; arc.style.top=y+"px";
        ov.appendChild(arc);
        var tilt=(j*60+step*17)+"deg";
        arc.animate([.15,1,1.65].map(function(scale,k){
          return {opacity:[0,.95,0][k],transform:"translate(-50%,-50%) rotate("+tilt+") scale("+scale+")"};
        }),{delay:j*47,duration:465}).onfinish=function(){this.effect.target.remove();};
      }
    }
    for (var i=0; i<count; i++) {
      var angle=(i+Math.random())*Math.PI*2/count, d=(.5+Math.random()*.54)*(90+step*66);
      var shard=document.createElement("i");
      shard.className="birth-bit";
      shard.style.left=x+"px";shard.style.top=y+"px";
      ov.appendChild(shard);
      var vx=Math.cos(angle)*d,vy=Math.sin(angle)*d;
      var motion=shard.animate([0,.25,.5,.75,1].map(function (t) {
        return {opacity:1-t*t,transform:"translate("+vx*t+"px,"+(vy*t+120*t*t)+"px) rotate("+(angle+t*6)+"rad) scale("+(1.35-t*.66)+")"};
      }),{duration:390+Math.random()*490,easing:"ease-out"});
      motion.onfinish=function () {this.effect.target.remove();};
    }
    var wave=document.createElement("i");
    wave.className="birth-wave";wave.style.left=x+"px";wave.style.top=y+"px";ov.appendChild(wave);
    wave.animate([{transform:"scale(.25)",opacity:.94},{transform:"scale("+(1+step*.67)+")",opacity:0}],{duration:550,easing:"ease-out"}).onfinish=function(){wave.remove();};
  }
  K.crackEgg = function (o) {
    return new Promise(function (resolve) {
      var rc = o.cls || "", taps = 0, done = false;
      var ov = document.createElement("div");
      ov.className = "cv-hatch " + rc;
      if (o.first) {
        ov.classList.add("cv-origin");
        ov.style.setProperty("--origin-cave", "url(" + JSON.stringify(K.asset("img/birth_cave.webp")) + ")");
      }
      if (o.color) ov.style.setProperty("--rc", o.color);
      ov.innerHTML = '<div class="cv-hbg"></div><div class="cv-hlight"></div>' + embers(18) +
        '<div class="cv-htxt">' + K.esc(o.intro || "سه بار بزن تا بشکنه!") + '</div><button class="cv-bigegg" aria-label="بزن">' + (o.first ? '<span class="birth-shell"><img draggable="false" alt="" src="'+K.esc(K.asset("img/birth_egg.webp"))+'"></span>' : eggSvg("big", false)) + '<span class="cv-leak"></span></button>' +
        '<div class="cv-hdots"><i></i><i></i><i></i></div><button class="cv-skip">رد کن</button>';
      if (o.first) {
        ov.insertAdjacentHTML("afterbegin", '<div class="birth-rock"></div><div class="birth-sky"></div>');

        if (o.birth) {
          ov.classList.add("cave-egg","cave-"+o.birth.rarity);
          ov.style.setProperty("--aura",(.16+o.birth.rank*.17).toFixed(2));
        }
        var scatter=prepareShell(ov.querySelector(".cv-bigegg"));
        if (K.preloadSounds) ov.addEventListener("pointerdown",function () {
          K.preloadSounds(["birth_pulse","birth_rise",o.birth ? o.birth.music : "birth_anthem"]);
        },{once:true});
      }
      document.body.appendChild(ov);
      requestAnimationFrame(function () { ov.classList.add("on"); });
      var egg = ov.querySelector(".cv-bigegg"), txt = ov.querySelector(".cv-htxt"), dots = ov.querySelectorAll(".cv-hdots i");
      function finish() {
        if (done) return;
        if (o.first) {
          done=true;ov.remove();resolve(false);return;
        }
        done = true; ov.classList.add("c1", "c2", "c3", "burst");
        K.sfx("hatch"); K.haptic("ok");
        setTimeout(function () { ov.remove(); resolve(); }, 620);
      }
      egg.onclick = function () {
        if (done || taps >= 3) return;
        taps++;
        ov.classList.add("c" + taps);
        egg.classList.remove("hit"); void egg.offsetWidth; egg.classList.add("hit");
        if (dots[taps - 1]) dots[taps - 1].classList.add("on");
        if (o.first) {
          birthImpact(ov,egg,taps,o.birth);
          K.sfx("egg",0,1.08-taps*.12);
          if(taps<3) K.sfx(taps===1?"birth_pulse":"birth_rise",0,o.birth ? 1.18-o.birth.rank*.095 : 1);
          else {
            var quiet=window.matchMedia("(prefers-reduced-motion: reduce)").matches;
            txt.textContent="پوسته داره می‌شکنه!";
            ov.classList.add("breach");
            K.sfx(o.birth ? o.birth.music : "birth_anthem",0,1,o.cue);
            setTimeout(function () {
              if (done) return;
              if(!quiet && ov.animate)scatter(ov);
              birthImpact(ov,egg,4,o.birth);
              ov.classList.add("burst");
              K.sfx("hatch");
            },quiet?120:630);
            setTimeout(function () {
              if(done)return;
              done=true;ov.remove();resolve(true);
            },quiet?320:1210);
            return;
          }
        } else { K.haptic("hit"); K.sfx("egg"); }
        if (taps === 1) txt.textContent = "ترک برداشت! یه چیزی داره تکون می‌خوره…";
        else if (taps === 2) txt.innerHTML = 'یه نور <b class="' + (o.wordCls || "c-" + rc) + '"' + (o.color ? ' style="color:' + o.color + '"' : "") + ">" + K.esc(o.word || "") + "</b> از ترک‌ها بیرون می‌زنه…";
        else setTimeout(finish, 120);
      };
      if (o.batch) ov.querySelector(".cv-skip").textContent = "رد کردن همه";
      ov.querySelector(".cv-skip").onclick = finish;
    });
  }

  K.screen("br_cave", {
    title: "غار هیولا", tab: "base",
    render: function (root, params, ctx) {
      return K.api.get("breed/cave/").then(function (d) {
        var refreshing = false;
        K.on(root, "base", function () { K.tab("base"); });
        if (!d.built) { setBadge(0); root.innerHTML = lockedState(d); return; }
        ctx.actions('<button class="iconbtn" id="br-guide" aria-label="راهنما">' + K.ic("info") + "</button>");
        var gb = document.getElementById("br-guide"); if (gb) gb.onclick = function () { guideSheet(d.rules); };

        function refresh() {
          if (refreshing) return;
          refreshing = true;
          K.after(1200, function () {
            K.api.get("breed/cave/").then(function (f) { refreshing = false; if (ctx.alive()) apply(f); }, function () { refreshing = false; });
          });
        }
        function draw() {
          setBadge(countReady(d));
          var html = "";
          if (d.rules.luck_pct > 0) html += '<div class="callout good">' + K.ic("spark") + "<span><b>هفته‌ی غار خوش‌شانس:</b> تخم‌هایی که این هفته باز می‌شن " + pct(d.rules.luck_pct) + " شانسِ بیشتر برای رده‌ی بالا دارن.</span></div>";
          html += '<div class="cv-head"><span>' + K.ic("cave") + "غار <span class=\"num\">" + K.n(d.jobs.length) + " / " + K.n(d.max_jobs) + "</span></span>" +
            '<span class="cv-wh">' + K.ic("flame") + "گرم کردن امروز <span class=\"num\">" + K.n(d.warm.left) + " / " + K.n(d.warm.daily) + "</span></span></div>";
          d.jobs.forEach(function (j, i) { html += jobCard(d, j, i); });
          if (d.jobs.length < d.max_jobs) html += emptyCard(d);
          else if (d.max_jobs === 1) html += '<p class="note">با اشتراک طلایی می‌تونی 2 جفت همزمان توی غار داشته باشی.</p>';

          if (d.eggs.length) {
            html += '<div class="h2">' + K.ic("egg") + 'لونه‌ها<span class="br-count num">' + K.n(d.eggs.length) + '</span></div><div class="cv-nests">' +
              d.eggs.map(nestTile).join("") + '</div><p class="note">چی توی تخم‌هاست؟ تا نشکنیشون هیچ‌کس نمی‌دونه. هر تخم یه کم خاکه‌ی فلز هم از پوسته‌اش می‌ده.</p>';
          }
          html += '<button class="btn ghost block mt" data-act="guide">' + K.ic("doc") + "راهنمای کامل غار</button>";
          root.innerHTML = html;
          live(root, "cave", function (el) {
            if (!el.closest(".cv-warm")) {
              var card = el.closest(".cv-job, .cv-nt");
              if (card) Array.prototype.forEach.call(card.querySelectorAll('[data-act="rush"],[data-act="egg-rush"],[data-act="cancel"],[data-act="warm"]'), function (b) { b.disabled = true; });
            }
            refresh();
          });
        }
        function apply(f) { d = f; draw(); }
        draw();

        K.on(root, "guide", function () { guideSheet(d.rules); });
        K.on(root, "new", function () { K.go("br_pair", { cave: d, at: Date.now() }); });
        K.on(root, "warm", function (el) {
          var id = el.dataset.id;
          K.api.post("breed/cave/warm/", { job: +id }, el).then(function (r) {
            K.haptic("ok"); K.sfx("collect");
            if (!ctx.alive()) return;
            apply(r);
            var sc = root.querySelector('.cv-job[data-job="' + id + '"] .cv-scene');
            if (sc) { sc.classList.add("warmed"); setTimeout(function () { sc.classList.remove("warmed"); }, 1700); }
            K.toast("غار گرم شد! " + (r.rules.warm_minutes / 60) + " ساعت زودتر تخم می‌ذارن.");
          }).catch(noop);
        });
        K.on(root, "lay", function (el) {
          K.api.post("breed/cave/lay/", { job: +el.dataset.id }, el).then(function (r) {
            K.invalidate("profile/creatures/"); K.haptic("ok"); K.sfx("collect"); K.toast("تخم رفت توی لونه! والدها آزاد شدن."); if (ctx.alive()) apply(r);
          }).catch(noop);
        });
        K.on(root, "hatch", function (el) {
          K.api.post("breed/cave/hatch/", { egg: +el.dataset.id }, el).then(function (r) {
            K.invalidate("profile/creatures/");
            if (ctx.alive() && r.cave) apply(r.cave);
            return K.caveBirth(r.child).then(function () {
              var lines = [];
              if (r.pity_used) lines.push("شمارنده‌ی شانس پر بود و این تخم حتماً " + K.rarLabel(r.top) + " درومد!");
              else lines.push(r.top_reached ? "به بالاترین رده‌ی ممکنِ این جفت رسید!" : "این‌بار نایابیِ پایین‌تری دراومد.");
              if (r.pity_left === 0 && !r.top_reached) lines.push("شمارنده‌ی شانس پر شد: تخم بعدیِ " + K.rarLabel(r.top) + " حتماً " + K.rarLabel(r.top) + " درمیاد.");
              else if (r.pity_left != null && !r.top_reached) lines.push("شمارنده‌ی شانس: " + r.pity_left + " بار دیگه تا " + K.rarLabel(r.top) + "ِ تضمینی.");
              lines.push("والدین: " + r.parents.join(" و "));
              return reveal({ title: r.pity_used ? "شانس تضمینی!" : r.top_reached ? "شانس آوردی!" : "تخم شکست!", creature: r.child, button: "عالیه",
                text: lines.join(" "),
                chips: r.shell_dust ? [K.ic("mdust") + '<span style="color:var(--text)">' + K.n(r.shell_dust) + " خاکه‌ی فلز</span>"] : [] });
            });
          }).catch(noop);
        });
        function rush(el, path, body, what, done) {
          K.confirm({ title: what, icon: "bolt", ok: "آره، فوری‌کن", cancel: "نه",
            html: "<p>با حداکثر <b class=\"t-diamond\">" + K.n(el.dataset.price) + " الماس</b> " + done + "</p><p class=\"sm\">هرچی زمانِ کمتری مونده باشه ارزون‌تر حساب می‌شه. موجودی الماس: " + K.n(K.res ? K.res.diamonds : d.diamonds) + "</p>" }).then(function (yes) {
            if (!yes) return;
            var before = K.res ? K.res.diamonds : null;
            K.api.post(path, body, el).then(function (r) {
              var spent = before != null && K.res ? before - K.res.diamonds : 0;
              K.invalidate("profile/creatures/"); K.haptic("ok"); K.toast(spent > 0 ? "فوری شد · " + fmt(spent) + " الماس" : "آماده بود؛ الماسی کم نشد."); if (ctx.alive()) apply(r);
            }).catch(noop);
          });
        }
        K.on(root, "rush", function (el) { rush(el, "breed/cave/finish/", { job: +el.dataset.id }, "فوری‌کردن جفت‌گیری", "همین الان تخم گذاشته می‌شه و والدها آزاد می‌شن."); });
        K.on(root, "egg-rush", function (el) { rush(el, "breed/cave/egg_finish/", { egg: +el.dataset.id }, "فوری‌کردن تخم", "همین الان آماده‌ی شکستن می‌شه."); });
        K.on(root, "cancel", function (el) {
          K.confirm({ title: "لغو جفت‌گیری", danger: true, ok: "آره، لغو کن", cancel: "انصراف", text: "هر دو هیولا آزاد می‌شن ولی دی‌ان‌ایای که خرج کردی برنمی‌گرده. مطمئنی؟" }).then(function (yes) {
            if (!yes) return;
            K.api.post("breed/cave/cancel/", { job: +el.dataset.id }, el).then(function (r) { K.invalidate("profile/creatures/"); K.toast("لغو شد. دی‌ان‌ای برنمی‌گرده."); if (ctx.alive()) apply(r); }).catch(noop);
          });
        });
      });
    }
  });

  // ═════════════════════════ the cave: choose a pair ═════════════════════════
  K.screen("br_pair", {
    title: "جفت بفرست غار", tab: "base",
    render: function (root, params, ctx) {
      var fresh = params.cave && Date.now() - (params.at || 0) < 60000;
      return (fresh ? Promise.resolve(params.cave) : K.api.get("breed/cave/")).then(function (cave) {
        var freeIds = {}, info = null, loading = false, seq = 0;
        params.cave = null;   // only the first paint may trust it
        cave.free_ids.forEach(function (id) { freeIds[id] = 1; });
        if (params.a && !freeIds[params.a.id]) params.a = null;
        if (params.b && !freeIds[params.b.id]) params.b = null;

        function oddsHtml() {
          if (loading || !info) return '<div class="sk" style="height:150px;margin-top:12px"></div>';
          var h = '<div class="h2">' + K.ic("gem") + 'شانس رده‌ی تخم</div><div class="panel pad">';
          if (info.certain) h += '<div class="br-odds"><i class="c-' + info.top + '" style="width:100%"></i></div><div class="br-legend"><span>' + rar(info.top) + "</span><span>حتماً " + pct(100) + "</span></div>";
          else h += '<div class="br-odds"><i class="c-' + info.top + '" style="width:' + info.top_pct + '%"></i><i class="c-' + info.fallback + '" style="width:' + info.fallback_pct + '%"></i></div>' +
            '<div class="br-legend"><span>' + rar(info.top) + " " + pct(info.top_pct) + "</span><span>" + rar(info.fallback) + " " + pct(info.fallback_pct) + "</span></div>";
          var notes = [];
          if (!info.certain) info.children.forEach(function (ch) {
            if (ch.halved) notes.push("اگه نوزاد «" + K.esc(ch.name) + "» (" + K.esc(K.elLabel(ch.element)) + ") باشه، شانس " + K.esc(K.rarLabel(info.top)) + " می‌شه " + pct(ch.top_pct) + ".");
          });
          if (info.pity && info.pity.sure) notes.push("شمارنده‌ی شانس پره: تخم بعدیِ " + K.esc(K.rarLabel(info.pity.rarity)) + " حتماً " + K.esc(K.rarLabel(info.pity.rarity)) + " درمیاد!");
          if (info.luck_pct > 0 && !info.certain) notes.push("هفته‌ی غار خوش‌شانس: اگه تخم همین هفته باز بشه " + pct(info.luck_pct) + " شانسِ بیشتر برای رده‌ی بالا داره.");
          notes.push("نژاد نوزاد تصادفیه: یکی از دو والد. رده هیچ‌وقت از والدین بالاتر نمی‌ره.");
          h += '<div class="br-notes">' + notes.map(function (n) { return "<p>" + n + "</p>"; }).join("") + "</div></div>" + pityHtml(info.pity);
          h += '<div class="panel kv mt"><div><span>' + K.ic("heart") + " زمان جفت‌گیری</span><span>" + K.dur(info.mating_seconds) + "</span></div>" +
            "<div><span>" + K.ic("egg") + " زمان رشد تخم</span><span>" + K.dur(info.hatch_seconds) + "</span></div>" +
            "<div><span>" + K.ic("dna") + ' هزینه</span><span class="' + (info.enough ? "t-dna" : "t-bad") + '">' + K.n(info.dna) + " دی‌ان‌ای</span></div>" +
            "<div><span>موجودی تو</span><span>" + K.n(info.have_dna) + " دی‌ان‌ای</span></div></div>";
          if (!info.enough) h += '<div class="callout bad mt">' + K.ic("warn") + "<span>دی‌ان‌ای کافی نداری؛ این جفت‌گیری " + K.n(info.dna) + " دی‌ان‌ای لازم داره.</span></div>";
          if (info.problem) h += '<div class="callout warn mt">' + K.ic("warn") + "<span>" + K.esc(info.problem) + "</span></div>";
          return h;
        }
        function draw() {
          var both = params.a && params.b;
          root.innerHTML = '<p class="lead">دو هیولای آزاد انتخاب کن. تا آخر جفت‌گیری هر دو مشغول می‌مونن؛ بعدش تخم می‌ذارن و آزاد می‌شن.</p>' +
            pair(params.a, params.b, "heart", "pick-a", "pick-b", "والد اول", "والد دوم") +
            (both ? oddsHtml() : '<div class="callout mt">' + K.ic("info") + "<span>والدین هم‌رده: " + pct(cave.rules.same_top_pct) + " همون رده. والدین متفاوت‌رده: بیشتر وقت‌ها رده‌ی پایین‌تر درمیاد. رده هیچ‌وقت از والدین بالاتر نمی‌ره.</span></div>" +
              '<button class="btn ghost block mt" data-act="guide">' + K.ic("doc") + "راهنمای کامل غار</button>") +
            '<div class="br-foot"><button class="btn primary lg block" data-act="go"' + (both && info && !loading && info.enough && !info.problem ? "" : " disabled") + ">" + K.ic("cave") + "بذارش توی غار" +
            (both && info && !loading ? '<span class="cost">' + K.ic("dna") + K.short(info.dna) + "</span>" : "") + "</button></div>";
        }
        function refresh() {
          info = null;
          if (!(params.a && params.b)) { loading = false; draw(); return; }
          loading = true; draw();
          var mine = ++seq;
          K.api.get("breed/cave/preview/?a=" + params.a.id + "&b=" + params.b.id).then(function (r) {
            if (mine !== seq || !ctx.alive()) return;
            info = r; loading = false; draw();
          }).catch(function (err) {
            if (mine !== seq || !ctx.alive()) return;
            loading = false; params.b = null; draw(); K.toast(err.message, "err");
          });
        }
        function pick(which) {
          var other = which === "a" ? params.b : params.a;
          K.pickCreature({ title: which === "a" ? "والد اول" : "والد دوم", sub: "فقط هیولاهای آزاد می‌تونن برن توی غار.", exclude: other ? [other.id] : [],
            disabled: function (c) { return freeIds[c.id] ? "" : c.active ? "هیولای فعالته؛ اول یکی دیگه رو فعال کن." : "الان مشغوله (معدن، غار یا مأموریت اعزامی)."; },
            note: null, empty: "هیولای آزادی نداری." }).then(function (c) {
            if (!c || !ctx.alive()) return;
            params[which] = c; refresh();
          });
        }
        K.on(root, "pick-a", function () { pick("a"); });
        K.on(root, "pick-b", function () { pick("b"); });
        K.on(root, "guide", function () { guideSheet(cave.rules); });
        K.on(root, "go", function (el) {
          if (!info) return;
          K.confirm({ title: "بفرستمشون توی غار؟", icon: "cave", ok: "بذارش توی غار", cancel: "بی‌خیال",
            html: "<p>«" + K.esc(params.a.name) + "» و «" + K.esc(params.b.name) + "» برای " + K.dur(info.mating_seconds) + " مشغول می‌شن. اگه لغو کنی دی‌ان‌ای برنمی‌گرده.</p>" +
              '<div class="items"><span class="it t-dna">' + K.ic("dna") + '<span style="color:var(--text)">' + K.n(info.dna) + " دی‌ان‌ای</span></span></div>" }).then(function (yes) {
            if (!yes) return;
            K.api.post("breed/cave/start/", { a: params.a.id, b: params.b.id }, el).then(function () {
              K.invalidate("profile/creatures/"); K.haptic("ok"); K.toast("رفتن توی غار!");
              if (ctx.alive()) K.back();
            }).catch(noop);
          });
        });
        if (!cave.built) { root.innerHTML = lockedState(cave); K.on(root, "base", function () { K.tab("base"); }); return; }
        refresh();
      });
    }
  });

  // ═════════════════════════ entry points ═════════════════════════
  K.hub("base", { id: "fusion", title: "ادغام", sub: "دو هیولای یکسان، یه ستاره بالاتر", icon: "merge", color: "var(--accent-2)", go: "br_fusion", order: 40, hall: HALL });
  K.hub("base", { id: "cave", title: "غار", sub: "جفت بفرست، تخم بگیر", icon: "egg", color: "var(--dna)", go: "br_cave", order: 42, hall: HALL });

  /* «ادغام» on the creature screen, like the bot's «ورود به فیوژن (N ستاره)»: always there below the last
     star — the fusion card explains what is missing. With the collection cached it also says whether a
     twin is waiting. Drawn as one of the upgrade-path tiles of 30_creature. */
  if (K.creatureActions) K.creatureActions.push({
    order: 40,
    render: function (c, me) {
      if (!me || me.hall_level < HALL || c.star >= 5) return "";
      var data = K.cache["profile/creatures/"], twins = 0;
      if (data) data.creatures.forEach(function (x) { if (x.id !== c.id && x.species === c.species && x.rarity === c.rarity && x.star === c.star) twins++; });
      return '<button class="cr-path wide' + (twins ? "" : " dim") + '" data-act="br-fuse" style="--pc:var(--accent-2)"><span class="ico-box">' + K.ic("merge") + '</span><span class="grow"><b>ادغام · رسیدن به ' + K.n(c.star + 1) + " ستاره</b><small>" +
        (twins ? K.n(twins) + " هیولای یکسان داری؛ سقف سطح و اندام‌ها بالاتر می‌ره" : "یه «" + K.esc(c.species) + "» دیگه با همین نایابی و ستاره لازمه") + '</small></span><span class="chev">' + K.ic("chevron") + "</span></button>";
    },
    bind: function (root, c) { K.on(root, "br-fuse", function () { K.go("br_fuse", { id: c.id, from: "creature" }); }); }
  });
})(window.K);
