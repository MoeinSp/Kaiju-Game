/* Display only the forge result already committed by the server. */
(function(K){
  "use strict";
  const clamp=x=>Math.max(0,Math.min(1,x)),tau=2*Math.PI;
  K.forgeShow=async function(before,after,result){
    if(document.hidden||K.fxOff("a_forge")||matchMedia("(prefers-reduced-motion: reduce)").matches)return;
    const cosmic=after.rarity==="cosmic",ascend=result.kind!=="forge",won=result.success!==false;
    const tier=cosmic?"کیهانی":"تایتان";
    const beats=ascend?(cosmic?[520,1240,1850,2360,2770,3100,3360]:[580,1270,1840,2340]):[350,850,1220];
    const hit=beats[beats.length-1],total=hit+(ascend?2250:1450);
    const color=cosmic?"#a479ff":"#ff7629",edge=cosmic?"#73eeff":"#ffd05b";
    const scene=document.createElement("dialog");
    scene.className="anvil-show";
    scene.style.setProperty("--fire",color);
    scene.innerHTML='<canvas></canvas><header><small></small><strong></strong></header><footer><div></div><b aria-live="polite"></b><button>رد کردن</button></footer>';
    const canvas=scene.querySelector("canvas"),c=canvas.getContext("2d");
    if(!c)return;
    const status=scene.querySelector("b"),meter=scene.querySelector("footer div"),button=scene.querySelector("button");
    scene.querySelector("header small").textContent=ascend?"تکامل به "+tier:"ارتقای "+tier;
    scene.querySelector("strong").textContent=before.name;
    status.textContent=cosmic?"تمرکز انرژی ستاره‌ها":"گداختن فلز";
    meter.innerHTML="<i></i>".repeat(beats.length);
    const imgs=[result.old_art||result.art||before.img,won?(result.art||after.img):(result.art||before.img)].map(url=>{
      const img=new Image();img.src=K.sized(url,"l");return img;
    });
    let frame,end,start,finished=false,index=0,w,h,s;
    const cue={};
    function resize(){
      w=scene.clientWidth;h=scene.clientHeight;s=Math.min(w*1.12,h*.76,740);
      const ratio=Math.min(2,window.devicePixelRatio||1);
      canvas.width=w*ratio;canvas.height=h*ratio;c.setTransform(ratio,0,0,ratio,w*ratio/2,h*ratio*.46);
    }
    function glow(x,y,r,col,a){
      if(r<=0)return;
      const grad=c.createRadialGradient(x,y,0,x,y,r);
      grad.addColorStop(0,col);grad.addColorStop(1,col+"00");
      c.globalAlpha=clamp(a);c.fillStyle=grad;c.fillRect(x-r,y-r,r*2,r*2);
    }
    const shards=Array.from({length:190},(_,i)=>({a:i*2.39996,r:.12+Math.random()*.54,v:.65+Math.random()*.65}));
    function soften(img){
      const layer=document.createElement("canvas"),g=layer.getContext("2d");
      layer.width=900;layer.height=675;
      g.drawImage(img,0,0,900,675);
      g.globalCompositeOperation="destination-in";
      for(const axis of [[900,0],[0,675]]){
        const grad=g.createLinearGradient(0,0,...axis);
        grad.addColorStop(0,"transparent");grad.addColorStop(.19,"black");grad.addColorStop(.81,"black");grad.addColorStop(1,"transparent");
        g.fillStyle=grad;g.fillRect(0,0,900,675);
      }
      return layer;
    }
    function picture(img,alpha,scale){
      if(alpha<=0)return;
      const width=s*scale,height=width*.75;
      c.globalAlpha=alpha;c.drawImage(img,-width/2,-height/2,width,height);
    }
    function draw(now){
      if(finished)return;
      if(start==null)start=now;
      const t=now-start,dt=t-hit,p=clamp(t/hit),wave=clamp(dt/850);
      while(index<beats.length&&t>=beats[index]){
        meter.children[index].classList.add("hot");index++;
        if(index===beats.length){
          K.haptic(won?"ok":"err");
          K.sfx(won?(cosmic?"nova":"levelup"):"break",0,won?1:.72,cue);
          status.textContent=won?(ascend?"تکامل موفق · "+tier+" +1":"ارتقا موفق · +"+result.level_after):"ارتقا شکست خورد · سطح +"+result.level_before+" حفظ شد";
          scene.classList.toggle("failed",!won);button.textContent="ادامه";
        }else{
          K.sfx(cosmic?"strike_"+index%3:"forge",0,.8+.38*p);K.haptic("hit");
        }
      }
      const age=index?t-beats[index-1]:999,shock=Math.pow(1-clamp(age/340),2);
      c.clearRect(-w/2,-h/2,w,h*1.1);c.save();
      c.translate(Math.sin(t*.102)*shock*10,Math.cos(t*.081)*shock*7);
      const mix=won?clamp((dt+60)/520):0;
      picture(imgs[0],1-mix,1+.03*Math.sin(t*.003)-p*.09);
      picture(imgs[1],mix,1+.24*(1-wave));
      c.globalCompositeOperation="lighter";
      const tint=!won&&dt>=0?"#fa3133":color;
      glow(0,0,s*.61,tint,.08+p*.16+shock*.44);
      // Orbiting fragments flatten into an accretion disc. Hot slag falls under gravity.
      for(let i=0;i<shards.length;i++){
        const f=shards[i],a=f.a+t*.0015*f.v*(1+p*p),u=(t*.00042*f.v+i*.033)%1;
        let x,y,dx,dy;
        if(dt>=0){
          const j=won?1-(1-wave)**3:wave;
          x=Math.cos(f.a)*s*f.r*j;y=Math.sin(f.a)*s*f.r*j+(won?0:s*j*j*.62);
          dx=x*.13;dy=y*.13;c.globalAlpha=(1-wave)*.96;
        }else if(cosmic){
          const r=s*(.17+.64*u)*(1-p*.62);
          x=r*Math.cos(a);y=r*Math.sin(a)*.38+x*.36;
          dx=-Math.sin(a)*r*.075;dy=Math.cos(a)*r*.032+dx*.36;c.globalAlpha=.72*Math.sin(Math.PI*u);
        }else{
          x=s*(f.r+.1)*Math.cos(f.a);y=s*(.65-u*1.32);
          dx=2*Math.sin(a);dy=3+f.r*12;c.globalAlpha=.62*Math.sin(Math.PI*u);
        }
        c.strokeStyle=i%4?tint:edge;c.lineWidth=.6+i%3*.65;
        c.beginPath();c.moveTo(x,y);c.lineTo(x+dx,y+dy);c.stroke();
      }
      if(shock>0){
        glow(0,0,s*.46,"#fff4d8",shock);
        for(let i=0;i<42;i++){
          const a=i*2.4+index,r=(1-shock)*shards[i].r*s;
          c.globalAlpha=shock;c.strokeStyle=i%3?edge:"#ffffff";c.lineWidth=2;
          c.beginPath();c.moveTo(r*Math.cos(a),r*Math.sin(a));c.lineTo(r*1.2*Math.cos(a),r*1.2*Math.sin(a));c.stroke();
        }
      }
      if(dt<0&&cosmic){
        for(let k=0;k<4;k++){
          c.beginPath();c.strokeStyle=k%2?edge:color;c.lineWidth=1.6;c.globalAlpha=.65;
          c.ellipse(0,0,s*(.42+.035*k)*(1-.55*p),s*.098,t*.00062+k*.12,t*.004+k,t*.004+k+4);c.stroke();
        }
      }else if(dt<0){
        // Hammer swings in an arc about its grip. The face lands on each beat.
        const remaining=beats[index]-t;
        if(remaining<310){
          c.save();c.globalCompositeOperation="source-over";c.globalAlpha=clamp((310-remaining)/90);
          c.scale(s/440,s/440);c.translate(142,140);c.rotate((remaining/310)**2*1.48-.71);
          c.fillStyle="#593226";c.fillRect(-8,-219,16,232);
          const steel=c.createLinearGradient(-68,0,68,0);
          ["#5e3b24","#ffe5a0","#734326","#303441","#fff3bb","#8c5027"].forEach((col,i)=>steel.addColorStop(i/5,col));
          c.fillStyle=steel;c.fillRect(-64,-239,128,64);c.fillStyle="#292633";c.fillRect(-40,-232,80,50);
          c.fillStyle=edge;c.font="bold 35px serif";c.textAlign="center";c.fillText("✦",0,-195);c.restore();
        }
      }
      if(dt>=0&&!won){
        c.globalAlpha=.72*(1-wave);c.strokeStyle="#ff4433";c.lineWidth=2;
        for(let j=0;j<7;j++){
          c.beginPath();c.moveTo(0,0);
          for(let k=1;k<11;k++){
            const a=j*tau/7+.13*Math.sin(k*57+j);c.lineTo(Math.cos(a)*s*k*.034,Math.sin(a)*s*k*.034);
          }
          c.stroke();
        }
      }
      c.restore();
      if(t<total)frame=requestAnimationFrame(draw);
    }
    return new Promise(resolve=>{
      function close(){
        if(finished)return;
        finished=cue.closed=true;clearTimeout(end);cancelAnimationFrame(frame);
        window.removeEventListener("resize",resize);scene.remove();if(cue.fade)cue.fade();resolve();
      }
      scene.onclose=button.onclick=close;
      document.body.appendChild(scene);
      try{
        scene.showModal();resize();window.addEventListener("resize",resize);
        end=setTimeout(close,total+1600);
        if(K.preloadSounds)K.preloadSounds(["forge","break","levelup","nova","strike_0","strike_1","strike_2"]);
        Promise.race([Promise.all(imgs.map(img=>img.decode().catch(()=>{}))),new Promise(r=>setTimeout(r,1100))]).then(()=>{
          if(finished)return;
          if(!imgs[0].naturalWidth||!imgs[1].naturalWidth)return close();
          imgs[0]=soften(imgs[0]);imgs[1]=soften(imgs[1]);
          clearTimeout(end);end=setTimeout(close,total);
          frame=requestAnimationFrame(draw);
        });
      }catch(err){close();}
    });
  };
})(window.K);
