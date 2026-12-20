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
  const debit=v=>v>0?"−"+n(v):"0";
  function crest(c,lost,color){
    c.save();c.translate(480,195);
    c.lineJoin="round";c.lineWidth=4;c.shadowColor=color;c.shadowBlur=15;
    function polygon(points,fill,stroke){
      c.beginPath();points.forEach(([x,y])=>c.lineTo(x,y));c.closePath();
      c.fillStyle=fill;c.fill();
      if(stroke){c.strokeStyle=stroke;c.stroke()}
    }
    if(lost){
      polygon([[-6,-58],[-59,-39],[-50,18],[-13,58],[-23,13],[-4,-3],[-25,-9]],"#3a101f",color);
      polygon([[14,-50],[64,-28],[52,24],[7,65],[21,12],[8,6],[32,-14]],"#520f20",color);
      polygon([[23,-85],[-13,-3],[6,-4],[-14,75],[23,-15],[3,-12]],"#ffe3bd");
    }else{
      for(const sign of [-1,1]){
        c.save();c.scale(sign,1);
        for(let i=0;i<3;i++)polygon([[41,-25+i*18],[118-i*17,-51+i*25],[94-i*17,-23+i*22],[42,-6+i*18]],"#ffdf8a");
        c.restore();
      }
      polygon([[0,-62],[56,-41],[50,15],[34,42],[0,66],[-34,42],[-50,15],[-56,-41]],"#053438","#ffe29b");
      polygon([[-32,-1],[-19,-10],[-6,6],[26,-26],[35,-15],[-7,30]],color);
    }
    c.restore();
  }
  function flourish(el,lost){
    if(matchMedia("(prefers-reduced-motion: reduce)").matches||!el.animate)return;
    const fx=document.createElement("span");fx.className="kr-burst";
    el.appendChild(fx);
    if(lost)el.animate([{transform:"translateX(0)"},{transform:"translateX(-4px)"},{transform:"translateX(3px)"},{transform:"none"}],{duration:280});
    for(let i=0;i<32;i++){
      const part=document.createElement("i"),a=i*2.39996,r=(.12+(i%7)*.043)*el.clientWidth;
      const x=Math.cos(a)*r,y=Math.sin(a)*r*.58;
      part.style.background=lost?(i%2?"#ff4834":"#ffb567"):(i%2?"#ffd98e":"#75ffef");
      part.style.borderRadius=lost?"1px":"50%";
      fx.appendChild(part);
      part.animate([{transform:"scale(.15)",opacity:0},{transform:"translate("+x*.42+"px,"+y*.6+"px)",opacity:1,offset:.23},
        {transform:"translate("+x+"px,"+(y+(lost?75:-62))+"px) rotate(210deg) scale(.3)",opacity:0}],
        {duration:1050+i%6*110,easing:"ease-out",fill:"both"});
    }
    setTimeout(()=>fx.remove(),1800);
  }
  function report(canvas,h,now,imgs){
    const c=canvas.getContext("2d"),color=h.won?"#ff5867":"#69f4cb";
    const text=(s,x,y,size,fill="#fff",width=860)=>{
      c.font="bold "+size+"px DuelVazir,Tahoma,sans-serif";
      c.fillStyle=fill;c.textAlign="center";c.fillText(s,x,y,width);
    };
    c.fillStyle="#091322";c.fillRect(0,0,960,610);
    c.save();c.translate(0,80);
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
    c.beginPath();c.moveTo(500,65);
    if(h.won){
      for(const [x,y] of [[478,108],[504,102],[459,213],[492,232],[468,271],[483,268]])c.lineTo(x,y);
    }
    c.lineTo(459,329);c.stroke();c.shadowBlur=0;
    crest(c,h.won,color);
    text(h.group?"دفاع گروهی":"دفاع آرنا",480,49,32,"#ffe1a0");
    text("مهاجم",115,48,26);text("مدافع · تو",836,48,26);
    text(h.attacker?.name||"مهاجم",233,320,36,"#fff",410);
    text(h.defender?.name||"مدافع",729,320,36,"#fff",410);
    const tint=c.createLinearGradient(0,0,960,0);
    tint.addColorStop(0,"#091322");tint.addColorStop(.5,h.won?"#621425":"#084539");tint.addColorStop(1,"#091322");
    c.fillStyle=tint;c.fillRect(0,341,960,85);
    for(const dir of [-1,1]){
      c.save();c.translate(480,384);c.scale(dir,1);
      c.fillStyle=h.won?color:"#ffdc87";
      for(let j=0;j<3;j++){
        c.beginPath();c.moveTo(172+j*28,-11);c.lineTo(192+j*28,0);c.lineTo(172+j*28,11);
        c.lineTo(180+j*28,0);c.fill();
      }
      c.restore();
    }
    text(h.won?"شکست در دفاع":"دفاع موفق",480,401,50,color,314);
    text(h.name+"  ·  قدرت "+n(h.power),635,487,32,"#e2ecff",602);
    text(K.dur(Math.max(60,now-h.at))+" پیش",165,487,28,"#b2c7df",295);
    c.fillStyle=color;c.fillRect(0,523,960,7);
    c.restore();
    c.fillStyle=h.won?"#330d1a":"#06272b";c.fillRect(0,0,960,80);
    const paid=h.coins>0||h.dna>0;
    text(paid?"غارت شد":h.won?"بدون غارت":"منابع محفوظ",814,53,33,paid?"#ffa0aa":color,244);
    c.direction="ltr";
    for(const [x,v,unit] of [[503,h.coins,"طلا"],[156,h.dna,"DNA"]]){
      text(debit(v),x-30,55,43,v>0?"#ff6476":color,206);
      text(unit,x+115,53,30,"#ecedfa",85);
    }
    c.direction="rtl";
    c.fillStyle=color;c.fillRect(0,78,960,2);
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
      canvas.width=960;canvas.height=610;b.appendChild(canvas);
      b.setAttribute("aria-label",(h.group?"گروه":"آرنا")+" · "+(h.won?"شکست":"دفاع موفق")+" · "+h.name+" · "+debit(h.coins)+" طلا و "+debit(h.dna)+" DNA");
      root.appendChild(b);
      report(canvas,h,now,[null,null]);
      Promise.all([get(h.attacker?.art),get(h.defender?.art),document.fonts.ready]).then(([a,d])=>{report(canvas,h,now,[a,d]);if(b.isConnected)flourish(b,h.won)});
      b.onclick=()=>{
        const d=dialog();d.appendChild(canvas.cloneNode());
        d.firstChild.getContext("2d").drawImage(canvas,0,0);
        const info=document.createElement("small");info.textContent="تصاویر کایجوهای فعال فعلی";d.appendChild(info);
        button(d,"بستن");d.showModal();flourish(d,h.won);K.combatCue(h.won?"lose":"win");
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
