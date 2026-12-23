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
    c.save();c.translate(480,292);c.scale(.60,.66);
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
  function report(canvas,h,imgs,icons){
    const c=canvas.getContext("2d"),color=h.won?"#ff6975":"#77ffcf";
    c.save();c.fillStyle="#0a1120";c.fillRect(0,0,960,610);
    function text(s,x,y,size,fill="#fff",width=860,align="center"){
      c.font="bold "+size+"px DuelVazir,Tahoma,sans-serif";
      c.fillStyle=fill;c.textAlign=align;c.fillText(s,x,y,width);
    }
    function icon(key,x,y,size){
      if(icons[key])c.drawImage(icons[key],x-size/2,y-size/2,size,size);
    }
    imgs.forEach((img,i)=>{
      const left=i?0:480,lost=i?h.won:!h.won;
      c.save();c.beginPath();c.rect(left,0,480,610);c.clip();
      if(img){
        // Fit the whole creature between the HUD and labels. Extend only the background.
        const scale=Math.min(406/img.width,360/img.height);
        const w=img.width*scale,hgt=img.height*scale,x=i?0:960-w,y=310-hgt/2;
        // Keep the full illustration outside the 148px central badge lane.
        c.drawImage(img,left,0,480,610);
        c.save();
        c.filter="blur(6px)";
        const edge=Math.max(1,Math.round(img.width*.065));
        c.drawImage(img,i?img.width-edge:0,0,edge,img.height,i?w-24:452,y,126,hgt);
        c.restore();
        c.save();
        c.translate(0,2*y);c.scale(1,-1);
        c.drawImage(img,x,y,w,hgt);
        c.drawImage(img,x,y-2*hgt,w,hgt);
        c.restore();
        c.drawImage(img,x,y,w,hgt);
      }
      if(lost){c.fillStyle="#26091544";c.fillRect(0,0,960,610)}
      c.restore();
    });
    let grad=c.createLinearGradient(0,0,0,610);
    [[0,"#020611fa"],[.24,"#040815bb"],[.34,"#04081500"],[.71,"#04081500"],[.83,"#030813cf"],[1,"#020514fa"]].forEach(([v,col])=>grad.addColorStop(v,col));
    c.fillStyle=grad;c.fillRect(0,0,960,610);
    const shade=c.createLinearGradient(348,0,612,0);
    shade.addColorStop(0,"#060a1400");shade.addColorStop(.5,"#060a14e0");shade.addColorStop(1,"#060a1400");
    c.fillStyle=shade;c.fillRect(348,0,264,610);
    const seam=c.createLinearGradient(0,0,0,490);
    seam.addColorStop(0,color);seam.addColorStop(.79,color);seam.addColorStop(1,color+"00");
    c.strokeStyle=seam;c.lineWidth=3;c.shadowBlur=15;c.shadowColor=color;
    c.beginPath();c.moveTo(480,145);c.lineTo(480,490);c.stroke();
    crest(c,h.won,color);
    c.shadowColor="#000";c.shadowBlur=9;
    text(h.name,930,46,38,"#fff",342,"right");
    text(h.alliance||"بدون اتحاد",930,91,30,"#ffdc90",342,"right");
    icon("power",907,123,48);
    c.direction="ltr";
    text(n(h.power),872,135,34,"#c0eaff",292,"right");
    for(const [y,v,key] of [[45,h.coins,"coin"],[111,h.dna,"dna"]]){
      icon(key,52,y,60);
      text(debit(v),96,y+14,43,v>0?"#ff6975":"#ffffff",292,"left");
    }
    if(!h.group&&h.cups){
      c.fillStyle="#050b1ad9";c.beginPath();if(c.roundRect)c.roundRect(408,345,144,45,22);else c.rect(408,345,144,45);c.fill();
      icon("trophy",516,367,43);
      text((h.cups>0?"+":"−")+n(Math.abs(h.cups)),456,380,33,h.cups>0?"#77ffcf":"#ff6975",92);
    }
    c.direction="rtl";
    text(h.defender?.name||"مدافع",28,534,35,"#fff",280,"left");
    text(h.attacker?.name||"مهاجم",932,534,35,"#fff",280,"right");
    text("مدافع · تو",28,579,27,"#d4e4ff",260,"left");
    text("مهاجم",932,579,27,"#d4e4ff",260,"right");
    text(h.group?"دفاع گروهی":"دفاع آرنا",480,525,30,"#ffe7ba",288);
    text(h.won?"شکست در دفاع":"دفاع موفق",480,574,53,color,335);
    c.restore();
  }
  function reportIcons(){
    return Promise.all(["coin","dna","power","trophy"].map(async key=>{
      return [key,await image(K.resourceURL(key))];
    })).then(Object.fromEntries);
  }
  K.defenseCards=function(root,rows,now){
    if(!root)return;
    const cache=new Map(),icons=reportIcons();
    const get=url=>{if(!cache.has(url))cache.set(url,image(url));return cache.get(url)};
    const note=document.createElement("small");
    note.textContent="تصاویر کایجوهای فعال فعلی · برای بزرگ‌نمایی بزن";
    root.appendChild(note);
    for(const h of rows){
      const b=document.createElement("button"),canvas=document.createElement("canvas");
      canvas.width=960;canvas.height=610;b.appendChild(canvas);
      b.setAttribute("aria-label",(h.group?"گروه":"آرنا")+" · "+(h.won?"شکست":"دفاع موفق")+" · "+h.name+" · "+debit(h.coins)+" طلا و "+debit(h.dna)+" DNA");
      root.appendChild(b);
      report(canvas,h,[null,null],{});
      Promise.all([get(h.attacker?.art),get(h.defender?.art),icons,document.fonts.load("700 32px DuelVazir").catch(()=>{})]).then(([a,d,art])=>{report(canvas,h,[a,d],art);if(b.isConnected)flourish(b,h.won)});
      b.onclick=()=>{
        const d=dialog();d.appendChild(canvas.cloneNode());
        d.firstChild.getContext("2d").drawImage(canvas,0,0);
        const info=document.createElement("small");info.textContent="تصاویر کایجوهای فعال فعلی";d.appendChild(info);
        button(d,"بستن");d.showModal();flourish(d,h.won);K.combatCue(h.won?"lose":"win");
      };
    }
  };
  K.evolve=async function(e){
    // Star changes already have a two-parent sequence in the fusion screen.
    if(!e || e.end<=e.start || document.hidden || (e.star && K.fusionShow))return;
    const [old,next]=await Promise.all([image(e.old),image(e.new)]);
    if(!old||!next||document.hidden)return;
    const tier=Math.max(2,Math.min(6,e.end)),sound="evolve_"+tier;
    const tone=({fire:"#ff9953",electric:"#ffdb68",water:"#68dfff",earth:"#a7f587",crystal:"#74f4d9",plasma:"#e39aff"})[e.element]||"#ffcf83";
    const accent=["#8beeff","#bca0ff","#ffd472","#ff676b","#fff2b0"][tier-2];
    const d=dialog(),cue={},quiet=matchMedia("(prefers-reduced-motion: reduce)").matches;
    d.classList.add("kr-evo");d.style.setProperty("--kr",tone);
    d.innerHTML='<header></header><section role="button" aria-label="ضربه برای تکامل" tabindex="0"><canvas></canvas></section><div class="kr-gauge"><i></i><i></i><i></i></div><b aria-live="polite"></b><small></small>';
    const sky=old.cloneNode();sky.className="kr-sky";sky.alt="";d.prepend(sky);
    const stage=d.querySelector("section"),title=d.querySelector("header"),sub=d.querySelector("b"),name=d.querySelector("small"),bars=d.querySelectorAll("i");
    const skip=button(d,"رد کردن"),unit=e.star?"ستاره":"استیج";
    const canvas=stage.firstChild,c=canvas.getContext("2d");
    const mask=document.createElement("canvas"),layer=document.createElement("canvas");
    const m=mask.getContext("2d"),l=layer.getContext("2d"),N=160;
    mask.width=mask.height=N;layer.width=layer.height=720;
    const clamp=x=>Math.min(1,Math.max(0,x)),smooth=x=>x*x*(3-2*x);
    const shade=document.createElement("canvas"),sc=shade.getContext("2d");
    shade.width=shade.height=N;
    const feather=sc.createImageData(N,N);
    for(let i=0;i<N*N;i++){
      const u=(i%N)/N,v=Math.floor(i/N)/N;
      const edge=Math.min(u,1-u,v,1-v);
      feather.data[i*4+3]=255*smooth(clamp(edge*(17+.7*Math.sin(16*u)+.6*Math.cos(23*v))));
    }
    sc.putImageData(feather,0,0);
    const pixels=m.createImageData(N,N),field=new Float32Array(N*N);

    const front=(x,y)=>.09+.8*(1-y)+.054*Math.sin(x*11+y*7)+.035*Math.cos(x*31-y*21)+.018*Math.sin(x*77+y*54);
    for(let i=0;i<field.length;i++)field[i]=front((i%N)/N,Math.floor(i/N)/N)+Math.random()*.025;
    let hits=0,at=0,from=0,z=0,done=false,ended=false,blast=false,frame,timer,w,h,S;
    function resize(){
      w=stage.clientWidth;h=stage.clientHeight;S=Math.min(w*.98,h*1.3,760);   // the whole picture (4:3) inside the screen
      const ratio=Math.min(2,devicePixelRatio||1);
      canvas.width=w*ratio;canvas.height=h*ratio;c.setTransform(ratio,0,0,ratio,w*ratio/2,h*ratio/2);
    }
    function renderArt(img,amount,width){
      const height=width*img.naturalHeight/img.naturalWidth;

      if(amount<1)for(let i=0;i<field.length;i++){
        const f=amount-field[i],j=i*4;
        pixels.data[j]=255;pixels.data[j+1]=205;pixels.data[j+2]=105;
        pixels.data[j+3]=255*clamp(f*12+.5);
      }
      if(amount<1)m.putImageData(pixels,0,0);
      l.globalCompositeOperation="source-over";l.drawImage(img,0,0,720,720);
      l.globalCompositeOperation="destination-in";l.drawImage(shade,0,0,720,720);
      if(amount<1)l.drawImage(mask,0,0,720,720);
      c.drawImage(layer,-width/2,-height/2,width,height);
    }
    function glow(x,y,r,color,a){
      const grad=c.createRadialGradient(x,y,0,x,y,r);
      grad.addColorStop(0,color);grad.addColorStop(1,color+"00");
      c.globalAlpha=clamp(a);c.fillStyle=grad;c.fillRect(x-r,y-r,2*r,2*r);
    }
    function hit(){
      if(ended||hits===3||(hits&&performance.now()-at<300))return;
      hits++;at=performance.now();from=z;
      bars[hits-1].classList.add("lit");
      sub.textContent=hits===3?"در حال تکامل…":n(3-hits)+" ضربهٔ دیگه";
      name.textContent=hits===3?"":e.name;
      K.haptic("hit");
      if(hits===3)K.sfx(sound,0,1,cue);
      else K.sfx(hits===1?"birth_pulse":"birth_rise",0,1.19-tier*.055);
    }
    if(K.preloadSounds)K.preloadSounds(["birth_pulse","birth_rise",sound]);
    stage.onclick=hit;
    stage.onkeydown=ev=>{if(ev.key===" "||ev.key==="Enter"){ev.preventDefault();if(!ev.repeat)hit();}};
    title.textContent=e.name+" · "+unit+" "+n(e.start);
    sub.textContent="برای تکامل، 3 ضربه بزن";
    name.textContent=unit+" بعدی  "+n(e.end);
    function run(t){
      if(ended)return;
      const elapsed=Math.max(0,t-at),last=hits===3,dt=elapsed-680;
      const p=hits?clamp(elapsed/(last?1120:600)):0;
      z=from+([0,.31,.54,1][hits]-from)*smooth(p);
      const strike=quiet||!hits?0:Math.pow(1-clamp(elapsed/480),2);
      const shock=quiet||!last||dt<0?0:Math.pow(1-clamp(dt/850),2);
      if(last&&dt>=0&&!blast){blast=true;sky.src=next.src;K.haptic("ok");}
      c.clearRect(-w/2,-h/2,w,h);c.save();
      const push=(strike*hits+shock*4)*tier;
      c.translate(push*Math.sin(t*.094),push*.65*Math.cos(t*.074));
      const size=S*(1+shock*.05+(quiet?0:.012*Math.sin(t/490))-.024*strike);
      if(z<1){c.globalAlpha=1-smooth(clamp((z-.72)/.28));renderArt(old,1,size);}
      c.globalAlpha=1;
      if(z>0)renderArt(next,z,size);
      c.globalCompositeOperation="lighter";
      if(z>0&&z<1){
        const height=size*next.naturalHeight/next.naturalWidth;
        for(let i=0;i<145;i++){
          const x=i/145,y=clamp(1-(z-.09)/.8);
          const edge=y+(front(x,y)-z)/.8;
          glow((x-.5)*size,(edge-.5)*height,12+2*tier,i%3?tone:accent,.12+strike*.25);
        }
      }
      if(!quiet){
        const power=shock+strike*.56;
        for(let i=0;i<32*tier;i++){
          const a=i*2.39996,u=(i*.417+t*.00023)%1;
          const radius=S*(.025+(i%21)*.023)*(1-power*.72);
          const x=Math.cos(a)*radius,y=Math.sin(a)*radius;
          c.globalAlpha=clamp(power+.36*Math.sin(u*Math.PI));
          c.strokeStyle=i%3?tone:accent;c.lineWidth=.5+(i%4)*.43;
          c.beginPath();c.moveTo(x,y);c.lineTo(x*(1+power*.54),y*(1+power*.54)-3*u);c.stroke();
        }
        if(power>.05){
          for(let i=0;i<tier-1;i++){
            const angle=i*2.4+t*.003;
            c.beginPath();c.moveTo(0,0);
            for(let j=1;j<20;j++){
              const r=S*j*.025,b=angle+.13*Math.sin(j*145+Math.floor(t/65));
              c.lineTo(Math.cos(b)*r,Math.sin(b)*r);
            }
            c.globalAlpha=power*.66;c.strokeStyle=accent;c.lineWidth=1.5;c.stroke();
          }
          glow(0,0,S*.66,tone,power*.85);
          glow(0,0,S*.55,"#fff9e6",shock);
        }
      }
      c.restore();
      if(last&&p===1&&!done){
        done=true;title.textContent="تکامل پیدا کرد!";
        sub.textContent=e.name+" · "+unit+" "+n(e.end);
        name.textContent="سطح "+n(e.level);skip.textContent="ادامه";
        timer=setTimeout(finish,2600);
      }
      frame=requestAnimationFrame(run);
    }
    let finish;
    return new Promise(resolve=>{
      finish=()=>{if(ended)return;ended=cue.closed=true;if(cue.fade)cue.fade();cancelAnimationFrame(frame);clearTimeout(timer);window.removeEventListener("resize",resize);d.remove();resolve();};
      d.onclose=finish;
      try{d.showModal();resize();window.addEventListener("resize",resize);frame=requestAnimationFrame(run);}catch(_){finish();}
    });
  };
})(window.K);
