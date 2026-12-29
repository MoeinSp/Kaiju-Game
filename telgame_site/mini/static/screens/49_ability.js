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
    const amounts=[r.coins && K.ic("coin")+n(r.coins)+" طلا", r.dna && K.ic("dna")+n(r.dna)+" DNA"].filter(Boolean);
    return title+" · "+(amounts.join(" و ") || "لوت قابل پرداختی نبود");
  }

  // Coordinates use a fixed logical field; CSS controls only the display scale.
  function position(t,ms){
    const a=ms*t.rate/10000000;
    return [180+121*Math.sin(t.phase/1000+a*t.direction),
            160+91*Math.sin(t.offset/1000+a*t.ratio/100)];
  }
  function locate(t,ms,i,focus){
    if(focus&&i===focus[0]&&ms>focus[1])ms=focus[1]+(ms-focus[1])*.35;
    return position(t,ms);
  }
  function score(s,shot,i,focus){
    if(!shot)return 0;
    const [ms,x,y]=shot,t=s.targets[i],[u,v]=locate(t,ms,i,focus);
    const d=Math.hypot(u-x,v-y);
    if(d<=s.core)return 3;
    if(d<=s.radius)return ms>=t.opens&&ms<t.closes?2:1;
    if(s.grace&&d<=s.radius+12){s.grace=false;return 1}
    return 0;
  }
  K.abilityDuel=function(initial,fight){
    if(!initial || initial.game!=="aim" || K.fxOff("a_ability") || !Element.prototype.animate || !document.createElement("dialog").showModal)
      return K.duel(fight);
    return new Promise(resolve=>{
      const dialog=document.createElement("dialog"), esc=K.esc;
      const lite=K.lite||matchMedia("(prefers-reduced-motion: reduce)").matches;
      const field=initial.field;
      dialog.className="aim-duel";dialog.dir="rtl";dialog.setAttribute("aria-label","نشانه‌گیری");
      dialog.style.setProperty("--field",'url("'+K.asset("img/duel-"+field.key+".jpg")+'")');
      dialog.style.setProperty("--skills",'url("'+K.asset("img/duel-skills.jpg")+'")');
      dialog.innerHTML='<header><b>نشانه‌گیری</b><span>'+esc(field.name)+' · '+n(field.value)+' '+esc(field.unit)+'</span><button data-close>خروج</button></header>'+
        '<div class="aim-score"><div>امتیاز <b data-score>0</b> از 18</div><div class="aim-dots">'+('<i></i>'.repeat(6))+'</div><div data-wave>موج 1 از 2</div></div>'+
        '<div class="aim-board"><div class="aim-stage" aria-label="روی هدف متحرک بزن">'+
        '<div class="aim-marker"><canvas></canvas><canvas class="aim-gold"></canvas></div>'+
        '<div class="aim-flash"><i class="aim-ripple"></i><b class="aim-value" dir="ltr"></b></div>'+
        '<div class="aim-final" hidden></div></div><div class="aim-clock"><i></i><b class="aim-window"></b></div></div>'+
        '<button class="aim-focus" disabled>تمرکز · کند کردن هدف</button>'+
        '<div class="aim-panel"><h3></h3><div data-msg aria-live="polite"></div><button data-start></button></div>'+
        '<details><summary>مهارت‌های فعال <span>'+initial.skills.map(m=>'<i style="background-position:'+((m.icon%3)*50)+'% '+[0,45,91][Math.floor(m.icon/3)]+'%"></i>').join("")+'</span></summary>'+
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
      let animations=[],timers=[],motion=null,combo=0;
      const sound=k=>K.combatCue(k);
      $("input").oninput=e=>K.setCombatVolume(e.target.value);
      $("input").onchange=()=>sound("tap");
      function cleanup(){
        for(const timer of timers)clearTimeout(timer);
        for(const animation of animations)animation.cancel();
        animations=[];timers=[];motion=null;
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
        $("[data-score]").textContent=points;
        $(".aim-score").classList.toggle("aim-earned",points>=s.goal);
        $("[data-wave]").textContent="موج "+number+" از 2";
        for(let i=0;i<3;i++)dots[(number-1)*3+i].className=["miss","save","hit","bull"][results[i]]||"";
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
      tiles.forEach((tile,i)=>paint(tile,i===1));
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
      function travel(t){
        const keys=[],n=Math.ceil(s.active/25);
        for(let k=0;k<=n;k++){
          const [x,y]=locate(t,k*s.active/n,slot,focus);
          keys.push({transform:transform(x,y)});
        }
        if(motion)motion.cancel();
        motion=run(marker,keys,s.active,base);
      }
      function shoot(e){
        if(!playing||slot<0||results[slot]!==undefined||!e.isPrimary||e.button!==0||document.hidden)return;
        // Match the native input timestamp to the animation timeline, even if the
        // main thread was busy before dispatch. Older WebViews may send epoch time.
        const ms=Math.floor((e.timeStamp>1e12?e.timeStamp-performance.timeOrigin:e.timeStamp)-base);
        if(ms<0||ms>=s.active)return;
        e.preventDefault();
        const rect=board.getBoundingClientRect();
        if(!rect.width||!rect.height)return;
        const x=Math.round((e.clientX-rect.left)*360/rect.width),y=Math.round((e.clientY-rect.top)*320/rect.height);
        if(x<0||x>360||y<0||y>320)return;
        const shot=shots[slot]=[ms,x,y],value=results[slot]=score(s,shot,slot,focus);
        combo=value>=2?combo+1:0;
        marker.style.visibility="hidden";slow.disabled=true;
        label.textContent=value?"+"+value:"خطا";
        flash.style.color=["#ff846b","#a9d8ff","#61fff1","#ffdd78"][value];
        flash.style.left=Math.min(92,Math.max(8,x/3.6))+"%";
        flash.style.top=Math.max(11,y/3.2)+"%";
        run(flash,[{opacity:1,transform:"scale(.8)"},{opacity:1,transform:"scale(1)",offset:.25},
          {opacity:0,transform:lite?"scale(1)":"translateY(-13px) scale(1.2)"}],340,performance.now());
        if(value&&!lite)run($(".aim-ripple"),[{transform:"scale(.45)",opacity:1},{transform:"scale(1.4)",opacity:0}],285,performance.now());
        title.textContent=["خطا","اصابت","ضربهٔ طلایی","وسط هدف!"][value]+(combo>1?" · "+combo+" پشت‌سرهم":"");
        meter(s.score+results.reduce((a,b)=>a+(b||0),0),s.wave+1);
        sound(value===3?"nova":value?"hit":"miss");
        if(value)K.haptic(value===3?"ok":"light");
      }
      board.addEventListener("pointerdown",shoot);
      slow.onclick=()=>{
        const ms=Math.floor(performance.now()-base);
        if(!playing||focus||slot<0||results[slot]!==undefined||ms<0||ms>=s.active)return;
        focus=[slot,ms];travel(s.targets[slot]);
        slow.disabled=true;slow.textContent="تمرکز فعال · 65٪ کندتر";sound("boost");
      };
      function prepareShot(i,time){
        cleanup();slot=i;base=time;
        const t=s.targets[i];
        marker.style.visibility="visible";slow.disabled=true;
        slow.textContent=focus?"تمرکز استفاده شد":"تمرکز · کند کردن هدف";
        travel(t);
        const preview=175,span=s.active+preview;
        run(marker,[{opacity:.42},{opacity:.42,offset:preview/span},{opacity:1,offset:(preview+1)/span},
           {opacity:1,offset:.999},{opacity:0}],span,time-preview);
        run(gold,[{opacity:0},{opacity:0,offset:(t.opens-1)/s.active},
           {opacity:1,offset:t.opens/s.active},{opacity:1,offset:(t.closes-1)/s.active},
           {opacity:0,offset:t.closes/s.active},{opacity:0}],s.active,time);
        run(clock,[{transform:"scaleX(1)"},{transform:"scaleX(0)"}],s.active,time);
        $(".aim-window").style.cssText="left:"+(100-100*t.closes/s.active)+"%;width:"+(100*(t.closes-t.opens)/s.active)+"%";
        at(time,()=>{
          title.textContent="شلیک "+(s.wave*3+i+1)+" از 6";
          slow.disabled=!!focus||results[i]!==undefined;
        });
        // Allow already timestamped taps to arrive before marking a timeout.
        at(time+s.active+95,()=>{
          if(results[i]===undefined){
            combo=0;results[i]=0;title.textContent="زمان تموم شد";sound("miss");
            dots[s.wave*3+i].className="miss";
          }
          slow.disabled=true;
        });
        if(i<2)at(time+s.slot-195,()=>prepareShot(i+1,time+s.slot));
        else at(time+s.slot,()=>{
          playing=false;marker.style.visibility="hidden";cleanup();
          request(s.wave+1,shots);
        });
      }
      function beginWave(){
        focus=null;slot=-1;results=[];shots=[null,null,null];playing=true;
        dialog.classList.add("aim-live");$("details").open=false;dialog.scrollTop=0;
        meter(s.score,s.wave+1);
        panel(s.wave?"موج دوم · سریع‌تر":"آماده","مرکز 3 · حلقهٔ طلایی 2 · آبی 1");
        sound("wave");
        const time=performance.now()+650;
        at(time-195,()=>prepareShot(0,time));
      }
      async function request(wave,inputs){
        panel("در حال ثبت…","نتیجهٔ نبرد اصلی محفوظ است.");
        marker.style.visibility="hidden";
        try{
          const next=await K.api.post("ability/aim/",{token:s.token,wave,shots:inputs,focus},null,true);
          if(closed)return;
          s=next;
          if(s.wave){results=s.last;meter(s.score,s.wave)}
          if(!s.done){beginWave();return}
          dialog.classList.remove("aim-live");
          const final=$(".aim-final");
          final.hidden=false;final.style.setProperty("--score",s.score*20+"deg");
          final.innerHTML="<b>"+s.score+"</b>حد نصاب "+s.goal;
          sound(s.reward?"win":"lose");
          panel(s.reward?"نشانه‌گیری موفق":"امتیاز کافی نبود",prize(s.reward)+(s.reward?.stones?" · "+K.ic("skill_stone")+n(s.reward.stones)+" سنگ مهارت":""),"نتیجهٔ اصلی",()=>dialog.close());
        }catch(error){
          if(closed)return;
          dialog.classList.remove("aim-live");
          const retry=!error.status||error.status>=500;
          panel("ثبت نشد",esc(error.message||"ارتباط قطع شد"),retry?"تلاش دوباره":"نتیجهٔ اصلی",retry?()=>request(wave,inputs):()=>dialog.close());
        }
      }
      marker.style.transform=transform(180,160);
      panel("برای پاداش "+s.goal+" از 18 بگیر","6 شلیک داری. مرکز همیشه 3 امتیازه. حلقهٔ آبی 1 و طلایی 2 امتیاز داره. هر موج یک‌بار با تمرکز هدف رو کند کن.","شروع نشانه‌گیری",()=>request(0));
      dialog.showModal();
      document.body.classList.add("aim-open");
    });
  };
})(window.K);
