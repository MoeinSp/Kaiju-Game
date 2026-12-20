(function(K){
  "use strict";
  const n=x=>Number(x||0).toLocaleString("en-US");
  function image(url){
    return new Promise(resolve=>{
      if(!url)return resolve(null);
      const img=new Image(), timer=setTimeout(()=>resolve(null),4000);
      img.onload=()=>{clearTimeout(timer);resolve(img)};
      img.onerror=()=>{clearTimeout(timer);resolve(null)};
      img.src=url;
    });
  }
  function dialog(){
    const d=document.createElement("dialog");
    d.className="kr-modal"; d.dir="rtl";
    document.body.appendChild(d);
    d.onclose=()=>d.remove();
    return d;
  }
  function button(d,label){
    const b=document.createElement("button");
    b.textContent=label;b.onclick=()=>d.close();d.appendChild(b);
    return b;
  }
  function report(canvas,h,now,imgs){
    const c=canvas.getContext("2d"),color=h.won?"#ff8065":"#69f4cb";
    const text=(s,x,y,size,fill="#fff",width=860)=>{
      c.font="bold "+size+"px DuelVazir,Tahoma,sans-serif";
      c.fillStyle=fill;c.textAlign="center";c.fillText(s,x,y,width);
    };
    c.fillStyle="#091322";c.fillRect(0,0,960,530);
    imgs.forEach((img,i)=>{
      const x=i?711:249, lost=i?h.won:!h.won;
      c.save();c.beginPath();
      (i?[[510,0],[960,0],[960,390],[450,390]]:[[0,0],[510,0],[450,390],[0,390]]).forEach(([a,b])=>c.lineTo(a,b));
      c.clip();
      if(img){
        const scale=Math.max(540/img.width,390/img.height);
        c.drawImage(img,x-img.width*scale/2,195-img.height*scale/2,img.width*scale,img.height*scale);
      }else text(i?"🛡":"⚔",x,215,100);
      c.fillStyle=lost?"#44122266":"#0e293a18";c.fillRect(0,0,960,390);
      c.restore();
    });
    let grad=c.createLinearGradient(0,0,0,390);
    [[0,"#030815ea"],[.28,"#07122400"],[.56,"#07122400"],[1,"#091322"]].forEach(([v,col])=>grad.addColorStop(v,col));
    c.fillStyle=grad;c.fillRect(0,0,960,390);
    c.strokeStyle=color;c.lineWidth=4;c.shadowBlur=15;c.shadowColor=color;
    c.beginPath();c.moveTo(500,65);c.lineTo(459,329);c.stroke();c.shadowBlur=0;
    c.fillStyle="#0a1125eb";c.beginPath();c.arc(480,195,46,0,Math.PI*2);c.fill();c.stroke();
    text("VS",480,207,32,color);
    text(h.group?"دفاع گروهی":"دفاع آرنا",480,49,32,"#ffe1a0");
    text("مهاجم",115,48,26);text("مدافع · تو",836,48,26);
    text(h.attacker?.name||"مهاجم",233,320,36,"#fff",410);
    text(h.defender?.name||"مدافع",729,320,36,"#fff",410);
    text(h.won?"شکست در دفاع":"دفاع موفق",480,389,49,color);
    text(h.name+"  ·  قدرت مهاجم "+n(h.power),480,441,30,"#e2ecff",904);
    text("غارت: "+n(h.coins)+" طلا و "+n(h.dna)+" DNA",695,497,28,"#ffdf95",485);
    text(K.dur(Math.max(60,now-h.at))+" پیش",213,497,26,"#b2c7df",355);
    c.fillStyle=color;c.fillRect(0,523,960,7);
  }
  K.defenseCards=function(root,rows,now){
    if(!root)return;
    const cache=new Map();
    const get=url=>{if(!cache.has(url))cache.set(url,image(url));return cache.get(url)};
    const note=document.createElement("small");
    note.textContent="تصاویر کایجوهای فعال فعلی · برای بزرگ‌نمایی بزن";
    root.appendChild(note);
    for(const h of rows){
      const b=document.createElement("button"),canvas=document.createElement("canvas");
      canvas.width=960;canvas.height=530;b.appendChild(canvas);
      b.setAttribute("aria-label",(h.group?"گروه":"آرنا")+" · "+(h.won?"شکست":"دفاع موفق")+" · "+h.name+" · "+n(h.coins)+" طلا و "+n(h.dna)+" DNA");
      root.appendChild(b);
      report(canvas,h,now,[null,null]);
      Promise.all([get(h.attacker?.art),get(h.defender?.art),document.fonts.ready]).then(([a,d])=>report(canvas,h,now,[a,d]));
      b.onclick=()=>{
        const d=dialog();d.appendChild(canvas.cloneNode());
        d.firstChild.getContext("2d").drawImage(canvas,0,0);
        const info=document.createElement("small");info.textContent="تصاویر کایجوهای فعال فعلی";d.appendChild(info);
        button(d,"بستن");d.showModal();
      };
    }
  };
  K.evolve=async function(e){
    if(!e || e.end<=e.start || document.hidden)return;
    const [old,next]=await Promise.race([Promise.all([image(e.old),image(e.new)]),new Promise(r=>setTimeout(()=>r([]),1800))]);
    if(!next||!old||document.hidden)return;
    const d=dialog(),tone=({fire:"#ff9953",electric:"#ffdb68",water:"#68dfff",earth:"#a7f587",crystal:"#74f4d9",plasma:"#e39aff"})[e.element]||"#ffcf83";
    d.classList.add("kr-evo");d.style.setProperty("--kr",tone);
    d.innerHTML='<header></header><section><div></div><canvas width="840" height="660"></canvas></section><b></b><small></small>';
    const stage=d.querySelector("section"),box=stage.querySelector("div"),title=d.querySelector("header"),sub=d.querySelector("b"),name=d.querySelector("small");
    box.append(old,next);next.style.opacity=0;
    let frame,ended=false,changed=false;
    const skip=button(d,"رد کردن");
    const reduced=matchMedia("(prefers-reduced-motion: reduce)").matches;
    const c=d.querySelector("canvas").getContext("2d");c.scale(2,2);
    const tau=2*Math.PI;
    const unit=e.star?"ستاره":"استیج";
    title.textContent=unit+" "+n(e.start);sub.textContent=e.name;name.textContent="سطح "+n(e.level);
    const ring=(r,a,start,angle,w)=>{
      c.globalAlpha=a;c.lineWidth=w;c.beginPath();c.arc(210,165,r,start,start+angle);c.stroke();
    };
    function reveal(){
      if(changed)return;changed=true;
      old.style.opacity=0;next.style.opacity=1;
      title.textContent="تکامل پیدا کرد!";
      sub.textContent=e.name+" · "+unit+" "+n(e.end);
      name.textContent="از "+unit+" "+n(e.start)+" به "+n(e.end)+" در سطح "+n(e.level);
      skip.textContent="ادامه";
      K.haptic("ok");K.combatCue("win");
    }
    function run(t){
      const p=Math.min(1,(t-start)/3100),q=Math.max(0,(p-.45)/.55);
      c.clearRect(0,0,420,330);c.strokeStyle=tone;c.shadowColor=tone;c.shadowBlur=10;
      if(p>=.45)reveal();
      const f=1-Math.pow(1-q,3);
      if(!changed){
        const r=156-124*Math.pow(p/.45,3);
        for(let i=0;i<6;i++)ring(r+i%2*9,.85,p*10+i*tau/6,.8,2);
      }else ring(14+240*f,1-f,0,tau,4);
      for(let i=0;i<78;i++){
        const a=i*2.39996+p*(changed?.55:2.6),distance=changed?f*(100+i%13*16):(1-p/.45)*(120+i%9*17);
        const x=210+Math.cos(a)*distance,y=165+Math.sin(a)*distance*.89+q*q*46;
        c.globalAlpha=changed?1-q:.7;c.fillStyle=i%3?tone:"#fff";
        c.beginPath();c.arc(x,y,1+i%3*.55,0,tau);c.fill();
      }
      const light=Math.max(0,1-Math.abs(p-.45)*7);
      if(light){
        const g=c.createRadialGradient(210,165,1,210,165,270);
        g.addColorStop(0,"#fff");g.addColorStop(.4,tone);g.addColorStop(1,tone+"00");
        c.globalAlpha=light;c.fillStyle=g;c.fillRect(0,0,420,330);
      }
      if(p<1&&!ended)frame=requestAnimationFrame(run);
    }
    const start=performance.now();
    return new Promise(resolve=>{
      const finish=()=>{if(ended)return;ended=true;cancelAnimationFrame(frame);clearTimeout(timer);clearTimeout(burst);d.remove();resolve()};
      const timer=setTimeout(finish,reduced?1900:4200);
      const burst=setTimeout(()=>{if(!ended)reveal()},1420);
      d.onclose=finish;
      try{
        d.showModal();
        if(reduced)reveal();
        else{K.combatCue("boost");frame=requestAnimationFrame(run)}
      }catch(_){finish()}
    });
  };
})(window.K);
