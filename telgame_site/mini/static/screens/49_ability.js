(function(K) {
  "use strict";
  const n = x=>Number(x||0).toLocaleString("en-US");
  function prize(r) {
    if (!r) return "پاداش اضافه نگرفتی. نتیجهٔ اصلی حفظ شد.";
    if (r.kind === "retry") return r.energy ? "یک انرژی گرفتی؛ دوباره تلاش کن!" : "انرژی‌ات از قبل پره.";
    if (r.dust) return K.ic("mdust")+n(r.dust)+" خاکهٔ فلز";
    if (r.minutes) return K.ic("speed")+"کارت سرعت "+n(r.minutes)+" دقیقه‌ای";
    const title = r.kind === "bonus" ? n(r.percent)+"٪ لوت بیشتر" :
      r.kind === "salvage" ? "نبرد رو باختی ولی لوت رو گرفتی!" : "پاداش تلاش";
    const amounts=[r.coins && K.ic("coin")+n(r.coins)+" طلا", r.dna && "<bdi>"+K.ic("dna")+n(r.dna)+" DNA</bdi>"].filter(Boolean);
    return title+" · "+(amounts.join(" و ") || "لوت قابل پرداختی نبود");
  }

  // Coordinates use a fixed logical field; CSS controls only the display scale.
  function position(t,ms){
    const a=ms*t.rate/10000000;
    return [180+121*Math.sin(t.phase/1000+a*t.direction),
            160+91*Math.sin(t.offset/1000+a*t.ratio/100)];
  }
  const trials={
    aim:{name:"نشانه‌گیری",turn:"شلیک",focus:"هدف",hint:"مرکز 3 · حلقهٔ طلایی 2 · آبی 1",
      intro:"6 شلیک داری. همون جایی که هدف رو می‌بینی بزن. مرکز همیشه 3 امتیازه. حلقهٔ آبی 1 و طلایی 2 امتیاز داره. هر موج یک‌بار با تمرکز هدف رو کند کن."},
    orbit:{name:"قفل مداری",turn:"قفل",focus:"عقربه",hint:"وقتی نوک عقربه به طلایی رسید بزن",
      intro:"وقتی نوک عقربه به قوس رنگی رسید، هر جای میدان بزن. طلایی 3 و آبی 2 امتیازه. تمرکز یک بار در هر موج نزدیک قوس عقربه رو کند می‌کنه."},
    slash:{name:"برش شهاب",turn:"برش",focus:"شهاب",hint:"قبل از خط قرمز در جهت فلش بکش",
      intro:"قبل از رسیدن شهاب به خط قرمز، هر جای میدان در جهت فلش بکش. برش دقیق 3 و نزدیک 2 امتیازه. هر موج یک بار می‌تونی سقوط رو کند کنی."}
  };
  function elapsed(t,ms,i,focus){
    if(!focus||focus[0]!==i)return ms;
    const onset=Math.max(focus[1],(t.cross||0)-(t.lead||185));
    return ms-Math.max(0,ms-onset)*.65;
  }
  function locate(t,ms,i,focus){
    return position(t,elapsed(t,ms,i,focus));
  }
  // The twin of aim._grade: a shot counts against every place the target had in the last moments,
  // because the screen shows it, and reports the finger, a few frames late.
  function seen(t){return Math.floor(Math.min(90,90*34500/t.rate))}
  function closest(t,ms,i,focus,x,y){
    let best=null;
    for(let k=0,back=seen(t);k<=back;k+=10){
      const [u,v]=locate(t,Math.max(0,ms-k),i,focus),d=Math.hypot(u-x,v-y);
      if(!best||d<best.d)best={d,x:u,y:v};
    }
    return best;
  }
  function score(s,shot,i,focus){
    if(!shot)return 0;
    const [ms,x,y]=shot,t=s.targets[i],time=elapsed(t,ms,i,focus);
    let distance,limit;
    if(s.game==="aim"){
      distance=closest(t,ms,i,focus,x,y).d;limit=s.radius;
      if(distance<=s.core)return 3;
      if(distance<=limit)return ms>=t.opens&&ms-seen(t)<t.closes?2:1;
    }else{
      let delta;
      if(s.game==="orbit")delta=(time-t.cross)*t.rate;
      else{
        const dx=x-shot[3],dy=y-shot[4];
        if(Math.hypot(dx,dy)<28||time*t.speed>=t.flight*100)return 0;
        delta=Math.atan2(dy,dx)*180/Math.PI-t.angle;
      }
      distance=Math.abs((delta+540)%360-180);limit=s.radius*1.5;
      if(distance<=s.core*1.25)return 3;
      if(distance<=limit)return 2;
    }
    if(s.grace&&distance<=limit+12){s.grace=false;return 1}
    return 0;
  }
  // a contest's prize is the «تف‌بازی» one (game/spitgame.py): server gives {prize, rival_cap, newbie}
  K.winPrize=function(m){
    const p=m.prize,cap=m.rival_cap,out=[];
    if(p){
      const what=p.kind==="speedup"?K.ic("clock")+K.n(p.n)+" کارت سرعت "+K.n(p.min||30)+" دقیقه‌ای":
        p.kind==="dust"?K.ic("mdust")+" "+K.n(p.n)+" خاکهٔ فلز":K.amounts({[p.kind]:p.n});
      out.push("جایزهٔ برد "+K.n(p.nth||1)+" امروز: <b>"+what+"</b>");
    }
    if(m.newbie)out.push((m.newbie.guest?"اولین بازیت! خوش اومدی: ":"با یه تازه‌وارد بازی کردی: ")+"<b>"+K.amounts({diamonds:m.newbie.n})+"</b>");
    if(cap)out.push(cap.last?"این آخرین جایزهٔ امروز با این حریف بود. تا فردا یکی دیگه پیدا کن.":"امروز از این حریف "+K.n(cap.n)+" جایزه گرفتی. تا فردا یکی دیگه پیدا کن.");
    return out;
  };
  K.playContest=function(match){
    if(!Element.prototype.animate||!document.createElement("dialog").showModal){
      K.toast("برای بازی مرورگر به‌روز لازم داری.","err");return Promise.resolve();
    }
    return K.abilityDuel({versus:true,game:match.game,token:match.code,field:match.field,
      radius:match.game==="aim"?27:24,core:10,skills:[],resumed:match.me.started,score:match.me.score,lives:match.me.lives,scores:match.players.filter(p=>!p.mine).map(p=>p.score)});
  };
  K.abilityDuel=function(initial,fight){
    const versus=!!initial?.versus;
    if(!initial || !Object.prototype.hasOwnProperty.call(trials,initial.game) || (!versus&&K.fxOff("a_ability")) || !Element.prototype.animate || !document.createElement("dialog").showModal)
      return K.duel(fight);
    return new Promise(resolve=>{
      const dialog=document.createElement("dialog"), esc=K.esc;
      const visit=Math.random().toString(36).slice(2,14);   // this opening of the screen (contests.step)
      const lite=K.lite||matchMedia("(prefers-reduced-motion: reduce)").matches;
      const field=initial.field,trial=trials[initial.game];
      const orbit=initial.game==="orbit",slash=initial.game==="slash";
      const boardArt=orbit?'<canvas class="trial-dial"></canvas>':slash?'<i class="trial-limit"></i><i class="trial-cut"></i>':'<i class="trial-ray"></i>';
      dialog.className="aim-duel trial-"+initial.game+(versus?" trial-record":"");dialog.dir="rtl";dialog.setAttribute("aria-label",trial.name);
      dialog.style.setProperty("--field",'url("'+K.asset("img/duel-"+field.key+".jpg")+'")');
      dialog.style.setProperty("--skills",'url("'+K.asset("img/duel-skills.jpg")+'")');
      const subtitle=versus?"رقابت رکوردی":esc(field.name)+' · '+n(field.value)+' '+esc(field.unit);
      dialog.innerHTML='<header><b>'+trial.name+'</b><span>'+subtitle+'</span><button data-close>خروج</button></header>'+
        '<div class="aim-score"><div>امتیاز <b data-score>'+n(initial.score)+'</b>'+(versus?"":" از 18")+'</div><div class="aim-dots">'+('<i></i>'.repeat(versus?3:6))+'</div><div data-wave>'+(versus?"بی‌نهایت":"موج 1 از 2")+'</div></div>'+
        (versus?'<div class="trial-vs"><span class="trial-hp"></span><span class="trial-rival"></span></div>':'')+
        '<div class="aim-board"><div class="aim-stage" aria-label="'+trial.hint+'">'+boardArt+
        '<div class="aim-marker"><canvas></canvas>'+(!orbit&&!slash?'<canvas class="aim-gold"></canvas>':'')+'</div>'+
        '<div class="aim-flash"><i class="aim-ripple"></i><b class="aim-value" dir="ltr"></b></div>'+
        '<i class="aim-mark"></i><div class="trial-spark"><i></i><i></i></div><div class="trial-burst"><i></i><i></i><i></i><i></i></div><div class="trial-combo" hidden></div>'+
        '<div class="aim-final" hidden></div></div><div class="aim-clock"><i></i><b class="aim-window"></b></div></div>'+
        '<button class="aim-focus" disabled>تمرکز · کند کردن هدف</button>'+
        '<div class="aim-panel"><h3></h3><div data-msg aria-live="polite"></div><button data-start></button></div>'+
        '<details><summary>'+(versus?"قوانین رقابت و صدا":"مهارت‌های فعال")+' <span>'+initial.skills.map(m=>'<i style="background-position:'+((m.icon%3)*50)+'% '+[0,45,91][Math.floor(m.icon/3)]+'%"></i>').join("")+'</span></summary>'+
        (versus?'<p>هر موج از قبلی سریع‌تره و هدفش کوچیک‌تر. الگو و سرعت برای همه یکیه. اسکیل، پژوهش و تمرکز غیرفعالن. از سومین ضربهٔ موفق پشت سر هم 1 امتیاز و از ششمین ضربه 2 امتیاز اضافه می‌گیری. ضربهٔ 1 امتیازی زنجیره رو قطع می‌کنه. خروج وسط موج یک جان کم می‌کنه. بعد از شروع، 2 دقیقه بی‌حرکتی مسابقه‌ت رو تموم می‌کنه.</p>':'')+
        initial.skills.map(m=>'<p><b>'+esc(m.name)+' · '+m.rank+'</b> '+esc(m.desc)+'</p>').join("")+
        (initial.energy?'<p>کنترل انرژی · موج دوم 6٪ کندتر</p>':'')+(initial.grace?'<p>استقامت · یک خطای نزدیک به لبه 1 امتیاز دارد.</p>':'')+
        '<label>صدا <input type="range" min="0" max="70" value="'+K.combatVolume()+'"></label></details>';
      document.body.append(dialog);
      const $=sel=>dialog.querySelector(sel);
      if(!$("canvas").getContext("2d")){dialog.remove();resolve();return}
      const start=$("[data-start]"),title=$("h3"),msg=$("[data-msg]"), dots=dialog.querySelectorAll(".aim-dots i");
      const slow=$(".aim-focus"),clock=$(".aim-clock i"),board=$(".aim-stage");
      const marker=$(".aim-marker"),gold=$(".aim-gold"),flash=$(".aim-flash");
      const label=$(".aim-value"),tiles=[...marker.querySelectorAll("canvas")];
      let s=initial,focus=null,shots,results,slot=-1,closed=false,playing=false,base=0;
      let fall=null,drag=null,animations=[],timers=[],motion=null,combo=0;
      let hearts=s.lives,total=s.score;
      const place=()=>1+s.scores.filter(v=>v>total).length;
      function rivals(){
        if(!versus)return;
        $(".trial-hp").innerHTML=[0,1,2].map(i=>'<i'+(i<hearts?' class="on"':'')+'>'+K.ic("heart")+'</i>').join("");
        $(".trial-rival").textContent=s.scores.length?"رتبه "+n(place())+" از "+n(s.scores.length+1)+" · صدر "+n(Math.max(total,s.scores[0])):"منتظر رقیب";
      }
      rivals();
      const sound=k=>K.combatCue(k);
      $("input").oninput=e=>K.setCombatVolume(e.target.value);
      $("input").onchange=()=>sound("tap");
      function cleanup(){
        for(const timer of timers)clearTimeout(timer);
        for(const animation of animations)animation.cancel();
        animations=[];timers=[];motion=fall=null;
      }
      dialog.onclose=()=>{
        closed=true;playing=false;cleanup();dialog.remove();
        if(!document.querySelector(".aim-duel[open]"))document.body.classList.remove("aim-open");
        resolve();
      };
      $("[data-close]").onclick=()=>dialog.close();
      function panel(heading,body,button,action){
        title.textContent=heading;msg.innerHTML=body;start.hidden=!button;
        start.textContent=button||"";start.disabled=false;start.onclick=action||null;
      }
      function meter(points,number){
        $("[data-score]").textContent=n(points);
        $(".aim-score").classList.toggle("aim-earned",!versus&&points>=s.goal);
        $("[data-wave]").textContent="موج "+n(number)+(versus?"":" از 2");
        for(let i=0;i<3;i++)dots[(versus?0:(number-1)*3)+i].className=["miss","save","hit","bull"][results[i]]||"";
        rivals();
      }
      // Two tiny static textures. No canvas drawing, layout reads or JS frame loop during travel.
      function paint(tile,hot){
        const scale=lite?1.5:2;
        tile.width=tile.height=96*scale;
        const c=tile.getContext("2d");
        c.scale(scale,scale);c.translate(48,48);
        const r=s.radius,core=s.core,ink=hot?"#ffbb45":"#5ce9ff";
        function arc(radius,color,width,a=0,len=2*Math.PI){
          c.beginPath();c.arc(0,0,radius,a,a+len);c.strokeStyle=color;c.lineWidth=width;c.stroke();
        }
        const g=c.createRadialGradient(0,0,core,0,0,48);
        g.addColorStop(0,ink);g.addColorStop(1,ink+"00");c.fillStyle=g;c.fillRect(-48,-48,96,96);
        c.beginPath();c.arc(0,0,r,0,2*Math.PI);c.fillStyle=hot?"#804007":"#08263a";c.fill();
        arc(r,"#fff8dd",2);arc(r-3,ink,1.5);
        for(let i=0;i<4;i++){
          arc(r+5,ink,3,i*Math.PI/2+.24,1.08);
          if(hot)arc(r+9,"#fff1c1",2,i*Math.PI/2+.48,.6);
        }
        c.beginPath();c.arc(0,0,core,0,Math.PI*2);c.fillStyle="#ff971d";c.fill();
        arc(core,"#fff5b9",1.5);arc(core/2,"#fffde1",core*.64);
        c.fillStyle="#fff";c.fillRect(-2,-2,4,4);
      }
      function texture(tile,size){
        const scale=lite?1.25:2;
        tile.width=tile.height=Math.round(size*scale);
        const c=tile.getContext("2d");
        c.scale(scale,scale);c.translate(size/2,size/2);
        return c;
      }
      function paintDial(){
        const c=texture($(".trial-dial"),276),tau=Math.PI*2;
        function ring(r,color,w,half=180){
          c.beginPath();c.arc(0,0,r,-half*Math.PI/180,half*Math.PI/180);
          c.strokeStyle=color;c.lineWidth=w;c.stroke();
        }
        const g=c.createRadialGradient(0,0,8,0,0,134);
        g.addColorStop(0,"#153650ed");g.addColorStop(.7,"#061323b3");g.addColorStop(1,"#040e19f5");
        c.fillStyle=g;c.beginPath();c.arc(0,0,133,0,tau);c.fill();
        ring(132,"#c69860",1.5);ring(122,"#465972",1);ring(109,"#29445d",15);ring(89,"#80b7cc80",1);
        for(let i=0;i<60;i++){
          c.save();c.rotate(i*tau/60);
          c.fillStyle=i%5?"#98c2df99":"#ffe1a3";c.fillRect(118, -1,i%5?4:11,2);
          if(!(i%5)){c.translate(80,0);c.rotate(Math.PI/4);c.fillRect(-2,-2,4,4)}
          c.restore();
        }
        c.shadowBlur=10;c.shadowColor="#4efff7";
        ring(109,"#45e5eb",16,s.radius*1.5);
        c.shadowColor="#ffa02e";ring(109,"#ffad2e",24,s.core*1.25);
        ring(109,"#fff4c0",4,s.core*1.25);c.shadowBlur=0;
        c.fillStyle="#fffbe7";c.fillRect(94,-1.5,32,3);
        const p=texture(tiles[0],276);
        p.shadowColor="#ff7356";p.shadowBlur=8;p.fillStyle="#ff764e";
        p.beginPath();p.moveTo(-32,0);p.lineTo(0,-8);p.lineTo(113,0);p.lineTo(0,8);p.closePath();p.fill();
        p.fillStyle="#fffbe3";p.fillRect(0,-1.5,110,3);
        p.beginPath();p.arc(0,0,15,0,tau);p.fill();
        p.fillStyle="#122333";p.beginPath();p.arc(0,0,11,0,tau);p.fill();
        p.rotate(Math.PI/4);p.fillStyle="#ffd36f";p.fillRect(-5,-5,10,10);
      }
      function paintMeteor(){
        const c=texture(tiles[0],96);
        c.shadowColor="#ff9940";c.shadowBlur=10;
        c.beginPath();c.arc(0,0,36,0,Math.PI*2);c.fillStyle="#200e22";c.fill();
        c.lineWidth=2;c.strokeStyle="#ff9a4a";c.stroke();c.shadowBlur=0;
        for(const [angle,color,r] of [[s.radius*1.5,"#5aefff",40],[s.core*1.25,"#ffd068",41]]){
          c.beginPath();c.arc(0,0,r,-angle*Math.PI/180,angle*Math.PI/180);c.strokeStyle=color;c.lineWidth=5;c.stroke();
        }
        c.lineCap="round";c.lineJoin="round";c.strokeStyle="#fff4be";c.lineWidth=7;
        c.beginPath();c.moveTo(-20,0);c.lineTo(20,0);c.moveTo(5,-16);c.lineTo(21,0);c.lineTo(5,16);c.stroke();
      }
      let drawn="";
      function draw(){   // the record contest shrinks the target every wave
        const size=s.radius+":"+s.core;
        if(size===drawn)return;
        drawn=size;
        if(orbit)paintDial();
        else if(slash)paintMeteor();
        else tiles.forEach((tile,i)=>paint(tile,i===1));
      }
      draw();
      function at(time,fn){
        timers.push(setTimeout(()=>{if(!closed)fn()},Math.max(0,time-performance.now())));
      }
      function run(el,frames,duration,time){
        const anim=el.animate(frames,{duration,fill:"both",easing:"linear"});
        anim.startTime=time;animations.push(anim);return anim;
      }
      // Percentage transforms stay aligned on orientation changes. Sampling every 25ms
      // bounds interpolation error to less than 0.2 logical pixels at maximum speed.
      function transform(x,y){
        return "translate3d("+((x-48)/.96).toFixed(3)+"%,"+((y-48)/.96).toFixed(3)+"%,0)";
      }
      function pose(t,ms){
        const time=elapsed(t,ms,slot,focus);
        if(orbit)return "rotate("+(t.angle+t.direction*(time-t.cross)*t.rate)+"deg)";
        if(slash)return transform(180,52+212*Math.min(1,time*t.speed/(100*t.flight)));
        return transform(...position(t,time));
      }
      function travel(t){
        let keys;
        if(orbit||slash){
          const times=[0],onset=focus&&focus[0]===slot?Math.max(focus[1],(t.cross||0)-185):s.active;
          if(onset>0&&onset<s.active)times.push(onset);
          if(slash){
            const drop=t.flight*100/t.speed;
            const end=drop<=onset?drop:onset+(drop-onset)/.35;
            if(end<s.active)times.push(end);
            times.sort((a,b)=>a-b);
            if(fall)fall.cancel();
            fall=run(tiles[0],[{opacity:1},{opacity:1,offset:.99},{opacity:.2}],end,base);
          }
          times.push(s.active);
          keys=times.map(ms=>({offset:ms/s.active,transform:pose(t,ms)}));
        }else{
          const n=Math.ceil(s.active/25);
          keys=Array.from({length:n+1},(_,k)=>({transform:pose(t,k*s.active/n)}));
        }
        if(motion)motion.cancel();
        motion=run(marker,keys,s.active,base);
      }
      function record(i,value){
        results[i]=value;
        combo=value>=2?combo+1:0;
        const bonus=versus?Math.min(2,Math.floor(combo/3)):0;
        if(versus&&!value)hearts--;
        total+=value+bonus;
        meter(total,s.wave+1);
        const badge=$(".trial-combo");
        badge.hidden=combo<2;
        if(combo>=2)badge.textContent=n(combo)+" پیاپی"+(bonus?" · "+bonus+" امتیاز اضافه":"");
        if(!lite){
          const burst=$(".trial-burst");
          burst.className="trial-burst "+(value===3?"perfect":value?"good":"fail");
          run(burst,[{opacity:0,transform:"scale(.92)"},{opacity:1,transform:"scale(1)",offset:.26},
            {opacity:0,transform:"scale(1.02)"}],320,performance.now());
        }
        return value+bonus;
      }
      function impact(t,ms,x,y){
        const spark=$(".trial-spark"),now=performance.now();
        if(orbit){
          const angle=(t.angle+t.direction*(elapsed(t,ms,slot,focus)-t.cross)*t.rate)*Math.PI/180;
          x=180+109*Math.cos(angle);y=160+109*Math.sin(angle);
        }else if(slash){
          x=180;y=52+212*elapsed(t,ms,slot,focus)*t.speed/(100*t.flight);
        }
        spark.style.left=x/3.6+"%";spark.style.top=y/3.2+"%";
        const spin=t.angle||0;
        run(spark,[{transform:"rotate("+spin+"deg) scale(.25)",opacity:1},
          {transform:"rotate("+spin+"deg) scale(1)",opacity:1,offset:.36},
          {transform:"rotate("+(spin+18)+"deg) scale(1.35)",opacity:0}],270,now);
        if(!slash&&!orbit){
          const ray=$(".trial-ray"),dx=180-x,dy=320-y;
          ray.style.cssText="left:"+x/3.6+"%;top:"+y/3.2+"%;width:"+Math.hypot(dx,dy)/3.6+"%";
          const angle="rotate("+Math.atan2(dy,dx)+"rad)";
          run(ray,[{transform:angle,opacity:1},{transform:angle+" scaleX(.01)",opacity:0}],145,now);
        }
      }
      function input(e){
        if(!playing||slot<0||results[slot]!==undefined||!e.isPrimary||e.button!==0||document.hidden)return;
        const ms=Math.floor((e.timeStamp>1e12?e.timeStamp-performance.timeOrigin:e.timeStamp)-base);
        if(ms<0||ms>=s.active)return;
        e.preventDefault();
        const rect=board.getBoundingClientRect();
        if(!rect.width||!rect.height)return;
        let x=Math.round((e.clientX-rect.left)*360/rect.width),y=Math.round((e.clientY-rect.top)*320/rect.height);
        // A fast swipe can finish beyond the board. Clip along its direction so
        // lifting outside the field doesn't turn a diagonal into a straight cut.
        if(slash&&e.type==="pointerup"&&drag){
          const dx=x-drag.x,dy=y-drag.y;
          const factor=Math.min(1,dx?(dx>0?360-drag.x:-drag.x)/dx:1,dy?(dy>0?320-drag.y:-drag.y)/dy:1);
          x=Math.round(drag.x+dx*factor);y=Math.round(drag.y+dy*factor);
        }
        if(x<0||x>360||y<0||y>320)return;
        if(slash&&e.type==="pointerdown"){
          drag={id:e.pointerId,x,y};board.setPointerCapture(e.pointerId);return;
        }
        const shot=[ms,x,y];
        let near=false,aside=0;
        if(slash){
          if(!drag||drag.id!==e.pointerId)return;
          shot.push(drag.x,drag.y);drag=null;
          const dx=x-shot[3],dy=y-shot[4],cut=$(".trial-cut");
          if(Math.hypot(dx,dy)<28)return;
          cut.style.cssText="left:"+shot[3]/3.6+"%;top:"+shot[4]/3.2+"%;width:"+Math.hypot(dx,dy)/3.6+"%;transform:rotate("+Math.atan2(dy,dx)+"rad)";
          run(cut,[{opacity:1},{opacity:0}],240,performance.now());
        }
        shots[slot]=shot;
        const value=score(s,shot,slot,focus),earned=record(slot,value);
        if(orbit){
          motion.cancel();marker.style.transform=pose(s.targets[slot],ms);
        }else if(slash)marker.style.visibility="hidden";
        else{   // the target stops where the shot met it, with the shot on it: a miss explains itself
          const met=closest(s.targets[slot],ms,slot,focus,x,y),mark=$(".aim-mark");
          motion.cancel();marker.style.transform=transform(met.x,met.y);
          near=!value&&met.d<=s.radius+16;
          if(!value)aside=y<met.y?-26:26;   // the word goes outward: both the mark and the target stay in view
          mark.style.left=x/3.6+"%";mark.style.top=y/3.2+"%";
          run(mark,[{opacity:1},{opacity:1,offset:.7},{opacity:0}],420,performance.now());
        }
        slow.disabled=true;
        label.textContent=value?"+"+earned:"خطا";
        flash.style.color=["#ff846b","#a9d8ff","#61fff1","#ffdd78"][value];
        flash.style.left=orbit?"50%":Math.min(92,Math.max(8,x/3.6))+"%";
        flash.style.top=orbit?"50%":Math.min(92,Math.max(11,(y+aside)/3.2))+"%";
        run(flash,[{opacity:1,transform:"scale(.8)"},{opacity:1,transform:"scale(1)",offset:.25},
          {opacity:0,transform:lite?"scale(1)":"translateY(-13px) scale(1.2)"}],340,performance.now());
        if(value&&!lite){
          run($(".aim-ripple"),[{transform:"scale(.45)",opacity:1},{transform:"scale(1.4)",opacity:0}],285,performance.now());
          impact(s.targets[slot],ms,x,y);
        }
        const words=orbit?["خارج از قوس","استقامت","قفل شد","قفل طلایی!"]:
          slash?["برش ناموفق","استقامت","برش موفق","برش دقیق!"]:["خطا","اصابت","ضربهٔ طلایی","وسط هدف!"];
        title.textContent=near?"نزدیک بود!":words[value];
        sound(value===3?(orbit?"mirror":slash?"break":"nova"):value?"hit":"miss");
        if(value)K.haptic(value===3?"ok":"light");
      }
      board.addEventListener("pointerdown",input);
      if(slash){
        board.addEventListener("pointerup",input);
        board.addEventListener("pointercancel",()=>{drag=null});
        board.addEventListener("lostpointercapture",()=>{drag=null});
      }
      if(!versus)slow.onclick=()=>{
        const ms=Math.floor(performance.now()-base);
        if(!playing||focus||slot<0||results[slot]!==undefined||ms<0||ms>=s.active)return;
        const t=s.targets[slot];
        if(slash&&ms*t.speed>=t.flight*100)return;
        focus=[slot,ms];travel(t);
        slow.disabled=true;slow.textContent=orbit?"تمرکز · نزدیک قوس 65٪ کندتر":"تمرکز فعال · 65٪ کندتر";sound("boost");
      };
      function prepareShot(i,time){
        cleanup();slot=i;base=time;
        const t=s.targets[i];drag=null;
        if(orbit){
          $(".trial-dial").style.transform="rotate("+t.angle+"deg)";
          marker.classList.toggle("ccw",t.direction<0);
        }
        if(slash)tiles[0].style.transform="rotate("+t.angle+"deg)";
        marker.style.visibility="visible";slow.disabled=true;
        slow.textContent=focus?"تمرکز استفاده شد":"تمرکز · کند کردن "+trial.focus;
        travel(t);
        const preview=175,span=s.active+preview;
        run(marker,[{opacity:.42},{opacity:.42,offset:preview/span},{opacity:1,offset:(preview+1)/span},
           {opacity:1,offset:.999},{opacity:0}],span,time-preview);
        if(gold){
          run(gold,[{opacity:0},{opacity:0,offset:(t.opens-1)/s.active},
             {opacity:1,offset:t.opens/s.active},{opacity:1,offset:(t.closes-1)/s.active},
             {opacity:0,offset:t.closes/s.active},{opacity:0}],s.active,time);
          $(".aim-window").style.cssText="left:"+(100-100*t.closes/s.active)+"%;width:"+(100*(t.closes-t.opens)/s.active)+"%";
        }
        run(clock,[{transform:"scaleX(1)"},{transform:"scaleX(0)"}],s.active,time);
        at(time,()=>{
          title.textContent=trial.turn+" "+n(s.wave*3+i+1)+(versus?"":" از 6");
          slow.disabled=versus||!!focus||results[i]!==undefined;
        });
        // Allow already timestamped taps to arrive before marking a timeout.
        at(time+s.active+95,()=>{
          if(results[i]===undefined){
            record(i,0);title.textContent="زمان تموم شد";sound("miss");
          }
          slow.disabled=true;
        });
        function submit(){
          playing=false;marker.style.visibility="hidden";cleanup();
          request(s.wave+1,shots);
        }
        if(i<2)at(time+s.slot-195,()=>{
          if(versus&&!hearts)at(time+s.slot,submit);
          else prepareShot(i+1,time+s.slot);
        });
        else at(time+s.slot,submit);
      }
      function beginWave(){
        focus=null;slot=-1;results=[];shots=[null,null,null];playing=true;draw();
        total=s.score;
        if(versus){hearts=s.lives;combo=s.combo}
        dialog.classList.add("aim-live");$("details").open=false;dialog.scrollTop=0;
        meter(s.score,s.wave+1);
        panel(versus?"موج "+n(s.wave+1)+(s.wave?" · سخت‌تر":""):s.wave?"موج دوم · سریع‌تر":"آماده",trial.hint);
        sound("wave");
        const time=performance.now()+(versus&&s.wave?430:650);
        at(time-195,()=>prepareShot(0,time));
      }
      async function request(wave,inputs){
        panel("در حال ثبت…",versus?"ثبت رکورد": "نتیجهٔ نبرد اصلی محفوظ است.");
        marker.style.visibility="hidden";
        try{
          const next=await K.api.post(versus?"contest/play/":"ability/aim/",{token:s.token,wave,shots:inputs,focus,...(versus?{visit}:{})},null,true);
          if(closed)return;
          s=next;
          if(versus){hearts=s.lives;total=s.score}
          if(s.wave){results=s.last;meter(s.score,s.wave)}
          if(!s.done){beginWave();return}
          dialog.classList.remove("aim-live");dialog.classList.add("trial-complete");
          const final=$(".aim-final");
          $(".trial-combo").hidden=true;
          if(versus){
            final.hidden=false;final.style.setProperty("--score","360deg");
            final.innerHTML="<b>"+n(s.score)+"</b>امتیاز";
            const result=({win:"قهرمان شدی!",loss:"رتبهٔ "+n(place()),draw:"اول مشترک!"})[s.result];
            sound(s.result==="win"?"win":s.result==="loss"?"lose":"wave");
            panel(result||"رکوردت ثبت شد",(s.timed_out?"مهلت بازی تموم شد · ":"")+"بهترین زنجیره "+n(s.best)+
              (s.scores.length?" · بالاترین امتیاز "+n(Math.max(s.score,s.scores[0])):" · منتظر رقیب")+K.winPrize(s).map(x=>"<br>"+x).join(""),"تابلوی رقابت",()=>dialog.close());
            return;
          }
          final.hidden=false;final.style.setProperty("--score",s.score*20+"deg");
          final.innerHTML="<b>"+s.score+"</b>حد نصاب "+s.goal;
          sound(s.reward?"win":"lose");
          panel(s.reward?"چالش موفق":"امتیاز کافی نبود",prize(s.reward)+(s.reward?.stones?" · "+K.ic("skill_stone")+n(s.reward.stones)+" سنگ مهارت":""),"نتیجهٔ اصلی",()=>dialog.close());
        }catch(error){
          if(closed)return;
          dialog.classList.remove("aim-live");
          const retry=!error.status||error.status>=500;
          panel("ثبت نشد",esc(error.message||"ارتباط قطع شد"),retry?"تلاش دوباره":versus?"تابلوی رقابت":"نتیجهٔ اصلی",retry?()=>request(wave,inputs):()=>dialog.close());
        }
      }
      if(orbit){
        $(".trial-dial").style.transform="rotate(-52deg)";
        marker.style.transform="rotate(-110deg)";
      }else{
        marker.style.transform=transform(180,slash?137:160);
        if(slash)tiles[0].style.transform="rotate(-45deg)";
      }
      if(versus)panel(n(hearts)+" جان · هر موج سخت‌تر",(initial.resumed?"وسط موج بیرون رفتی؛ با ادامه، یک جان کم می‌شه. ":"")+trial.hint+". هر خطا یک جان کم می‌کنه. همه بدون اسکیل بازی می‌کنن. از 3 ضربهٔ پیاپی امتیاز اضافه می‌گیری.",s.score?"ادامهٔ رقابت":"شروع رقابت",()=>request(0));
      else panel("برای پاداش "+s.goal+" از 18 بگیر",trial.intro,"شروع "+trial.name,()=>request(0));
      dialog.showModal();
      document.body.classList.add("aim-open");
    });
  };
})(window.K);
