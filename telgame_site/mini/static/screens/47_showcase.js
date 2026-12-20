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
  function statIcon(c,type,x,y){
    c.save();c.translate(x,y);c.lineJoin="round";c.lineCap="round";
    if(type==="coin"){
      const g=c.createLinearGradient(-18,-24,18,24);
      ["#fffbc1","#ffc028","#d57905"].forEach((v,i)=>g.addColorStop(i/2,v));
      c.fillStyle=g;c.strokeStyle="#ffe596";c.lineWidth=3;
      c.beginPath();c.arc(0,0,26,0,Math.PI*2);c.fill();c.stroke();
      c.strokeStyle="#b96700";c.beginPath();c.arc(0,0,19,0,Math.PI*2);c.stroke();
      c.fillStyle="#fff5a0";c.fill(new Path2D("M0 -15 L6 -5 L14 0 L6 5 L0 15 L-6 5 L-14 0 L-6 -5 Z"));
    }else if(type==="dna"){
      c.rotate(.52);c.lineWidth=3;c.strokeStyle="#c6ffef";
      for(let j=-24;j<=24;j+=6){
        const w=15*Math.cos(j*Math.PI/24);
        c.beginPath();c.moveTo(-w,j);c.lineTo(w,j);c.stroke();
      }
      c.lineWidth=6;
      for(let i of [-1,1]){
        c.strokeStyle=i>0?"#31e8bc":"#75caff";c.beginPath();
        for(let j=-27;j<=27;j++)c.lineTo(15*i*Math.cos(j*Math.PI/24),j);
        c.stroke();
      }
    }else{
      c.strokeStyle="#80dfff";c.lineWidth=6;
      c.stroke(new Path2D("M-17 1 L0 -15 L17 1 M-17 16 L0 0 L17 16"));
    }
    c.restore();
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
    text(h.won?"شکست در دفاع":"دفاع موفق",480,401,50,color,314);
    text(h.name,775,487,32,"#e2ecff",320);
    statIcon(c,"power",565,475);text(n(h.power),425,487,33,"#c7ebff",207);
    text(K.dur(Math.max(60,now-h.at))+" پیش",165,487,28,"#b2c7df",295);
    c.fillStyle=color;c.fillRect(0,523,960,7);
    c.restore();
    c.fillStyle=h.won?"#330d1a":"#06272b";c.fillRect(0,0,960,80);
    const paid=h.coins>0||h.dna>0;
    text(paid?"غارت شد":h.won?"بدون غارت":"منابع محفوظ",814,53,33,paid?"#ffa0aa":color,244);
    c.direction="ltr";
    for(const [x,v,unit] of [[503,h.coins,"coin"],[156,h.dna,"dna"]]){
      text(debit(v),x-30,55,43,v>0?"#ff6476":color,206);
      statIcon(c,unit,x+115,40);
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
      Promise.all([get(h.attacker?.art),get(h.defender?.art),document.fonts.load("700 32px DuelVazir").catch(()=>{})]).then(([a,d])=>{report(canvas,h,now,[a,d]);if(b.isConnected)flourish(b,h.won)});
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
    d.innerHTML='<header></header><section><div></div><canvas width="840" height="660"></canvas></section><div class="kr-gauge"><i></i><i></i><i></i></div><b aria-live="polite"></b><small></small>';
    const stage=d.querySelector("section"),box=stage.querySelector("div"),title=d.querySelector("header"),sub=d.querySelector("b"),name=d.querySelector("small");
    box.append(old,next);next.style.opacity=0;
    const skip=button(d,"رد کردن"),unit=e.star?"ستاره":"استیج";
    const reduced=matchMedia("(prefers-reduced-motion: reduce)").matches;
    const c=d.querySelector("canvas").getContext("2d");c.scale(2,2);
    const tau=Math.PI*2,clamp=x=>Math.min(1,Math.max(0,x)),smooth=x=>x*x*(3-2*x);
    let frame,timer,auto,hits=0,ended=false,done=false,at=0,duration=0,from=0,target=0,progress=0;
    title.textContent=e.name+" · "+unit+" "+n(e.start);
    sub.textContent="برای تکامل، 3 ضربه بزن";
    name.textContent="روی کایجو بزن";
    stage.tabIndex=0;stage.setAttribute("role","button");stage.setAttribute("aria-label","ضربه برای تکامل");
    const bars=d.querySelectorAll(".kr-gauge i");
    function hit(){
      if(ended||hits===3||performance.now()<at+duration)return;
      clearTimeout(auto);hits++;at=performance.now();from=progress;
      target=[0,.24,.55,1][hits];duration=reduced?260:hits===3?1650:770;
      bars[hits-1].classList.add("lit");
      sub.textContent=hits===3?"در حال تکامل…":n(3-hits)+" ضربهٔ دیگه";
      name.textContent=hits===3?"سطح "+n(e.level):"روی کایجو بزن";
      if(!reduced&&box.animate)box.animate([{transform:"translateY(0)"},{transform:"translateY(5px)"},{transform:"translateY(-3px)"},{transform:"none"}],{duration:280});
      K.haptic("ok");K.combatCue("evo"+hits);
      if(hits<3)auto=setTimeout(hit,duration+1450);
    }
    stage.onclick=hit;
    stage.onkeydown=ev=>{if(ev.key===" "||ev.key==="Enter"){ev.preventDefault();hit()}};
    function arc(r,angle,len,alpha,w){
      c.globalAlpha=clamp(alpha);c.lineWidth=w;c.beginPath();c.arc(210,165,r,angle,angle+len);c.stroke();
    }
    function run(t){
      if(ended)return;
      const p=hits?clamp((t-at)/duration):0,u=smooth(p);
      progress=from+(target-from)*u;
      const z=progress,edge=z*155;
      next.style.opacity=String(smooth(clamp(z*1.6)));
      old.style.opacity=String(1-smooth(z));
      if(!reduced){
        const mask="radial-gradient(ellipse at 50% 46%, black "+Math.max(0,edge-48)+"%,transparent "+(edge+12)+"%)";
        next.style.maskImage=mask;next.style.webkitMaskImage=mask;
      }
      c.clearRect(0,0,420,330);
      c.save();c.globalCompositeOperation="lighter";c.strokeStyle=tone;c.shadowColor=tone;c.shadowBlur=6;
      if(!reduced){
        const pulse=hits?Math.pow(1-p,3):0;
        for(let i=0;i<12;i++){
          arc(130+4*Math.sin(t/410),i*tau/12+t*.00032,.38,.48*(1-z),1.6);
          arc(143,i*tau/12-t*.0002,.12,(1-z)*.8,2);
        }
        if(pulse){
          arc(24+205*Math.sqrt(p),0,tau,pulse,3);
          let light=c.createRadialGradient(210,165,0,210,165,165);
          light.addColorStop(0,"#fff");light.addColorStop(.28,tone);light.addColorStop(1,tone+"00");
          c.globalAlpha=pulse*.72;c.fillStyle=light;c.fillRect(0,0,420,330);
          for(let j=0;j<7;j++){
            c.beginPath();c.moveTo(210,165);
            for(let k=1;k<=10;k++){
              const a=j*tau/7+.13*Math.sin(k*27+j+hits)+hits;
              c.lineTo(210+k*17*Math.cos(a),165+k*17*Math.sin(a));
            }
            c.lineWidth=1.6;c.stroke();
          }
        }
        c.shadowBlur=0;
        for(let i=0;i<82;i++){
          const a=i*2.39996,rad=(t*.00027+i*.193)%1;
          const r=hits&&p<1?18+(1-Math.pow(1-p,3))*(86+i%13*16):80+rad*118;
          const x=210+Math.cos(a)*r,y=165+Math.sin(a)*r*.83;
          c.globalAlpha=hits&&p<1?(1-p)*.95:Math.sin(rad*Math.PI)*.65*(1-z);
          c.fillStyle=i%3?tone:"#fff";
          c.beginPath();c.arc(x,y,1+i%3*.56,0,tau);c.fill();
        }
      }
      c.restore();
      if(hits===3&&p===1&&!done){
        done=true;title.textContent="تکامل پیدا کرد!";
        sub.textContent=e.name+" · "+unit+" "+n(e.end);
        name.textContent="از "+unit+" "+n(e.start)+" به "+n(e.end)+" در سطح "+n(e.level);
        skip.textContent="ادامه";K.combatCue("evoRise");
        clearTimeout(timer);timer=setTimeout(finish,2300);return;
      }
      frame=requestAnimationFrame(run);
    }
    let finish;
    return new Promise(resolve=>{
      finish=()=>{if(ended)return;ended=true;cancelAnimationFrame(frame);clearTimeout(timer);clearTimeout(auto);d.remove();resolve()};
      d.onclose=finish;
      try{
        d.showModal();timer=setTimeout(finish,14000);
        auto=setTimeout(hit,2800);frame=requestAnimationFrame(run);
      }catch(_){finish()}
    });
  };
})(window.K);
