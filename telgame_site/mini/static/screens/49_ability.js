(function(K) {
  "use strict";
  const intents = {strike:"ضربه", shield:"سپر", charge:"شارژ"};
  const symbols = {guard:"◈",bait:"⤴",spark:"ϟ",mirror:"◉",break:"⚔",drain:"✧",storm:"✹",nova:"✺",rift:"⌛"};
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
  function battleFX(scene, field) {
    const canvas=scene.querySelector("canvas"), c=canvas.getContext("2d");
    const reduced=matchMedia("(prefers-reduced-motion: reduce)").matches;
    const tau=Math.PI*2;
    const tones={guard:"#51efff",bait:"#ffc448",spark:"#ffe634",mirror:"#d57aff",break:"#ff562b",drain:"#72ff50",storm:"#54b9ff",nova:"#ff9622",rift:"#fb62ff"};
    const cold=["diamond","silver","master"].includes(field.key);
    const arena=!!scene.closest(".ab-arena");
    const dust=Array.from({length:42},()=>[Math.random()*450,Math.random()*280,8+Math.random()*22,Math.random()*2]);
    let fx=null,frame,last=0;
    canvas.width=900;canvas.height=560;
    c.scale(2,2);
    function line(points,col,width){
      c.strokeStyle=col;c.lineWidth=width;c.beginPath();
      points.forEach(([x,y],i)=>i?c.lineTo(x,y):c.moveTo(x,y));c.stroke();
    }
    function circle(x,y,r,col,ratio=1){
      c.beginPath();c.ellipse(x,y,r,r*ratio,0,0,tau);c.strokeStyle=col;c.lineWidth=2;c.stroke();
    }
    function flare(x,y,r,col){
      const g=c.createRadialGradient(x,y,0,x,y,r);g.addColorStop(0,"#fff");g.addColorStop(.24,col);g.addColorStop(1,col+"00");
      c.fillStyle=g;c.fillRect(x-r,y-r,2*r,2*r);
    }
    function action(p){
      const {id,hit,points}=fx, color=hit?(fx.aura||tones[id]):"#ff5137";
      c.save();
      if(!hit){c.translate(450,0);c.scale(-1,1)}
      const t=Math.min(1,p/.46), x=342-240*t,y=145-44*Math.sin(t*Math.PI);
      c.globalAlpha=Math.min(1,(1-p)*3);
      c.shadowColor=color;c.shadowBlur=6;

      if(p<.46){
        c.globalAlpha=.64;
        flare(x,y,fx.boosted?45:24,color);
        for(let i=1;i<=13;i++){
          const a=Math.max(0,t-i*.022);
          c.globalAlpha=(14-i)*.024;
          flare(342-240*a,145-44*Math.sin(a*Math.PI),17-i*.7,color)
        }
        c.globalAlpha=.88;
      }
      if(p<.49){
        if(id==="spark"||id==="storm"){
          for(let k=0;k<(id==="storm"?5:2);k++){
            const start=id==="storm"?[100+k*45,0]:[337,144];
            const path=Array.from({length:17},(_,j)=>[start[0]+(x-start[0])*j/16+(Math.random()-.5)*12,start[1]+(y-start[1])*j/16+(Math.random()-.5)*25]);
            line(path,color,4);line(path,"white",1.3);
          }
        }else if(id==="drain"){
          for(let i=0;i<17;i++){const u=(t+i/17)%1;flare(100+240*u,145+29*Math.sin(u*tau+i),9,color)}
        }else if(id==="break"||id==="bait"){
          for(let i=0;i<3;i++){
            const a=x+i*15;
            line([[a+60,75],[a,140],[a-38,216]],color,7-i*2);
            line([[a+60,75],[a,140],[a-38,216]],"#fff",1);
          }
        }else if(id==="mirror"||id==="guard"){
          const r=28+16*Math.sin(t*Math.PI);
          for(let k=0;k<3;k++){
            const pts=Array.from({length:7},(_,i)=>[x+k*10+r*.66*Math.cos(i*tau/6),145+r*Math.sin(i*tau/6)]);
            line(pts,k===0?"#fff":color,2);
          }
          if(id==="mirror")line([[100,100],[x,145],[100,190]],color,4);
        }else if(id==="rift"){
          for(let i=0;i<8;i++){circle(x,y,14+i*6,color,.25+i/12);c.translate(x,y);c.rotate(.45);c.translate(-x,-y)}
          flare(x,y,36,color);
        }else{
          for(let i=5;i>=0;i--)flare(x+i*15,y+i*2,47-i*7,color);
        }
      }
      if(p>.46){
        const q=(p-.46)/.54;
        c.globalAlpha=1-q;

        c.shadowBlur=0;
        const power=fx.boosted?1.36:1;
        c.globalAlpha=Math.pow(1-q,4)*.88;
        flare(102,145,115*power,color);
        c.globalAlpha=(1-q)*.34;
        circle(102,145,(12+92*Math.sqrt(q))*power,color,.77);
        for(let i=0;i<38;i++){
          const angle=i*2.39996,speed=power*(62+((i*73)%126)),u=1-Math.exp(-q*2.4);
          const vx=Math.cos(angle)*speed,vy=Math.sin(angle)*speed*.76-30;
          const sx=102+vx*u,sy=145+vy*u+88*q*q;
          c.globalAlpha=Math.max(0,1-q*(1+i%4*.19));
          line([[sx,sy],[sx-vx*.065*(1-u),sy-(vy*(1-u)+73*q)*.065]],i%3?color:'#fff4c4',.8+i%3*.45);
          if(i%3===0)flare(sx,sy,5,color)
        }
        for(let i=0;i<7;i++){
          c.globalAlpha=.12*Math.sin(q*Math.PI);
          flare(102+Math.sin(i*7)*q*78,145-q*(50+i*9),26+q*39,'#9b887b')
        }
      }
      c.restore();
      c.save();c.textAlign="center";c.font="bold 28px DuelVazir";c.lineWidth=5;c.strokeStyle="#091322";c.fillStyle=color;
      const label=hit?"+"+n(points):"×", pos=hit?103:347;
      if(p>.4){c.strokeText(label,pos,111-60*p);c.fillText(label,pos,111-60*p)}
      c.restore();
    }
    function animate(now){
      if(!scene.isConnected)return;
      frame=requestAnimationFrame(animate);
      if(now-last<(fx?16:35))return;
      last=now;c.clearRect(0,0,450,280);
      c.save();c.globalCompositeOperation="lighter";
      for(const [x,y,v,s] of dust){
        c.globalAlpha=.6+.35*Math.sin(x+now/360);
        c.fillStyle=cold?"#b5eeff":field.key==="forest"?"#d1ff65":"#ffae46";
        c.fillRect(x+8*Math.sin(now/960+y),(y+now*v/1000*(cold?1:-1)%280+280)%280,s,s*1.6);
      }
      c.globalAlpha=.7;
      if(!arena) for(const x of [103,347]){
        const col=x===103?"#ff7840":"#36edff";
        circle(x,209,71+3*Math.sin(now/350),col,.16);
        flare(x+70*Math.cos(now/460),209+12*Math.sin(now/460),9,col);
      }
      c.restore();
      if(fx){const p=(now-fx.at)/850;if(p>=1)fx=null;else if(p>=0)action(p)}
    }
    if(!reduced)frame=requestAnimationFrame(animate);
    return {
      stop(){cancelAnimationFrame(frame)},
      async banner(text){
        if(K.combatCue && text.startsWith("موج")) K.combatCue("wave");
        if(reduced)return;
        const b=document.createElement("div");
        b.className="ab-flash";b.textContent=text;scene.appendChild(b);
        await new Promise(r=>setTimeout(r,760));b.remove();
      },
      async cast(id,points,boosted,art){
        if(reduced){ if(K.combatCue)K.combatCue(points?id:"miss"); return; }
        if(boosted){
          const b=document.createElement("div");
          b.className="ab-flash";b.textContent="ضربهٔ دوبرابر";scene.appendChild(b);
          if(K.combatCue)K.combatCue("boost");
          await new Promise(r=>setTimeout(r,570));b.remove();
        }

        const special=art && (art.ultimate||art.rank===5);
        if(special){
          await this.banner(art.name);
          scene.classList.add("awake");
        }
        K.combatCue(id);fx={id,hit:!!points,points,boosted:boosted||special,aura:special?scene.style.getPropertyValue("--aura"):null,at:performance.now()};
        const target=scene.querySelector(points?".ab-foe":".ab-me");
        if(scene.animate) {

          const dir=points?-1:1,attacker=scene.querySelector(points?".ab-me":".ab-foe");
          const kick=(el,frames,duration,delay=0)=>el.animate(frames.map(([x,y,a])=>({transform:'translate('+dir*x+'px,'+y+'px) scale('+a+')'})),{duration,delay,easing:'ease-in-out'});
          if(arena){
            kick(attacker,[[0,0,1],[-4,1,.98],[12,-2,1.12],[0,0,1]],760);
            const slash=document.createElement("s");
            slash.className="ab-slash";
            slash.style.setProperty("--strike",points?(tones[id]||"#ffcf83"):"#ff6044");
            slash.style.left=points?"23%":"77%";
            scene.appendChild(slash);
            slash.animate([{transform:"rotate(32deg) scaleY(0)",opacity:0},{transform:"rotate(32deg) scaleY(1)",opacity:1,offset:.28},{transform:"rotate(32deg) scaleY(1.18)",opacity:0}],{duration:350,delay:345});
            setTimeout(()=>slash.remove(),720);
          }else kick(attacker,[[0,0,1],[-5,2,.97],[17,-3,1.05],[5,0,1.01],[0,0,1]],640);
          kick(target,[[0,0,1],[special?17:10,-3,.96],[-2,1,1.01],[0,0,1]],345,385);
          kick(scene,[[0,0,1],[2,1,1.012],[-1,-1,1.006],[0,0,1]],185,385);
          target.animate([{filter:'brightness(1)'},{filter:'brightness(1.48)'},{filter:'brightness(1)'}],{delay:378,duration:190});
        }
        await new Promise(r=>setTimeout(r,385));
        if(K.haptic)K.haptic(points?"ok":"");
        if(K.combatCue)K.combatCue(points?"hit":"miss");
        await new Promise(r=>setTimeout(r,460));
        scene.classList.remove("awake");
      }
    };
  }
  function portrait(w, side) {
    return '<figure class="ab-'+side+'">'+(w.img?'<img alt="" src="'+K.esc(w.img)+'">':'<strong>⚔</strong>')+
      '<figcaption>'+K.esc(w.name || (side==="me"?"کایجوی من":"حریف"))+'</figcaption></figure>';
  }
  K.abilityDuel = function(state, fight) {
    if (!state || K.fxOff("a_ability")) return K.duel(fight);
    return new Promise(function(resolve) {
      const dialog=document.createElement("dialog");
      dialog.className=fight.fx==="a_arena"?"ab-stage ab-arena":"ab-stage";
      dialog.dir="rtl";
      dialog.setAttribute("aria-label","دوئل ابیلیتی");
      dialog.innerHTML='<header><b>دوئل ابیلیتی</b><span>نبرد اصلی · '+(state.main?"برد":"باخت")+'</span></header>'+
        '<div class="ab-scene">'+portrait(fight.me,"me")+portrait(fight.foe,"foe")+'<canvas aria-hidden="true"></canvas><i>VS</i></div>'+
        '<section aria-live="polite"></section><div class="ab-actions"></div><footer><button data-exit>رد کردن دوئل</button><span>فقط برای پاداش اضافه</span></footer>';
      const volume=document.createElement("label");
      volume.className="ab-volume";
      volume.innerHTML='صدای نبرد <input type="range" min="0" max="70" value="'+K.combatVolume()+'"><span>'+K.combatVolume()+'%</span>';
      if(fight.fx==="a_arena"){
        const sound=document.createElement("details");
        sound.innerHTML="<summary>صدای نبرد</summary>";
        sound.appendChild(volume);
        dialog.querySelector("header").appendChild(sound);
      }
      const slider=volume.querySelector("input");
      slider.oninput=()=>{K.setCombatVolume(slider.value);volume.lastChild.textContent=slider.value+"%"};
      slider.onchange=()=>K.combatCue("tap");
      if(!volume.parentNode)dialog.querySelector("header").after(volume);
      document.body.appendChild(dialog);
      const area=dialog.querySelector("section"), buttons=dialog.querySelector(".ab-actions"), scene=dialog.querySelector(".ab-scene");
      const field=state.field||{name:"دروازهٔ خسوف",key:"master",value:0,unit:"کاپ"};
      dialog.style.setProperty("--ab-art",'url("'+K.asset("img/duel-"+field.key+".jpg")+'")');
      dialog.style.setProperty("--ab-icons",'url("'+K.asset("img/duel-skills.jpg")+'")');
      dialog.querySelector("header b").textContent=field.name;
      dialog.querySelector("header span").textContent=n(field.value)+" "+field.unit+" · "+(state.main?"برد اصلی":"باخت اصلی");
      const fx=battleFX(scene,field);
      const palette={royal:"#efbc59",shadow:"#c168ff",cyber:"#3aeaff",undead:"#86ef68",divine:"#fff5bc",cosmic:"#f178ef"};
      const style=(state.skin||"").split("_").pop();
      const aura=palette[style] || (style==="exclusive"?K.skinGlow(state.skin):"#80f6ec");
      scene.style.setProperty("--aura",aura);
      if(style){
        const me=scene.querySelector(".ab-me");
        me.style.setProperty("--sig",aura);
        me.insertAdjacentHTML("afterbegin",K.skinFx(state.skin,8));
        if(state.skin_art)K.skinEntrance(scene,{key:state.skin,name:state.skin_name,serial:state.serial,img:state.skin_art});
      }
      let busy=false, combo=0, armed=false;
      function draw() {
        const s=state;
        scene.querySelector(":scope > i").textContent=combo>1?"×"+n(combo):"VS";
        const msg=(s.last&&s.last.points?"+"+n(s.last.points)+" امتیاز  ":"")+K.ic("health").repeat(s.lives)+"♡".repeat(3-s.lives);
        area.innerHTML='<div class="ab-line"><b>امتیاز '+n(s.score)+' از '+n(s.goal)+'</b><span>'+msg+'</span></div>'+
          '<div class="ab-meter"><i style="width:'+Math.min(100,s.score*100/s.goal)+'%"></i></div>';
        if(s.done) {
          area.innerHTML+='<h2>'+(s.reward?"دوئل رو بردی!":"دوئل رو باختی")+'</h2><p>'+prize(s.reward)+(s.reward&&s.reward.stones?' · '+K.ic('skill_stone')+n(s.reward.stones)+' سنگ مهارت':'')+'</p>';
          buttons.innerHTML="";
          if(K.combatCue) K.combatCue(s.reward?"win":"lose");
          scene.classList.add(s.reward?"ab-victory":"ab-defeat");
          dialog.querySelector("footer").innerHTML='<button data-exit>نمایش نتیجهٔ اصلی</button>';
          return;
        }
        const current=s.turn%3;
        const hints=s.clues||[];
        const sequence=hints.map((choices,i)=>'<div class="'+(i===current?"now":i<current?"past":"")+'"><small>'+
          (i<current?"✓":i===current?"اکنون":"بعدی")+" · "+n(s.turn-current+i+1)+'</small><b>'+choices.map(x=>intents[x]).join(" یا ")+'</b></div>').join("");
        area.innerHTML+='<div class="ab-line"><strong>موج '+n(1+Math.floor(s.turn/3))+' از 2</strong><span>حریف · یک ضربه، یک سپر، یک شارژ</span></div>'+
          '<div class="ab-clues">'+sequence+'</div>'+
          '<div class="ab-line"><b>تمرکز '+n(s.focus)+' از '+n(s.cap||3)+'</b><button data-boost aria-pressed="'+armed+'" '+(!s.boost?"disabled":"")+'>'+
          (!s.boost?"×2 خرج شد":armed?"×2 فعال · لغو":"ضربهٔ ×2")+'</button><button data-guide>راهنما</button></div>'+
          '<div class="ab-tip">'+(armed?"ریسک دوبرابر · خطا دو جان کم می‌کند":s.last?"حرکت قبلی حریف: "+intents[s.last.intent]+" · "+(s.last.repeated?"حرکتت رو خوند":s.last.points?"ضدحرکت موفق":"یک ضدحرکت دیگه لازم بود"):"اول سرنخ قطعی رو پیدا کن، بعد گزینه‌های تکراری رو حذف کن.")+'</div>';
        if(s.note)area.querySelector(".ab-tip").textContent=s.note;
        buttons.innerHTML=s.moves.map(function(m,i) {
          i=m.icon??i;
          const spent=m.ultimate&&s.used;
          const repeated=s.last&&s.last.move===m.id;
          const cost=m.cost>0?"−"+n(m.cost):"+"+n(-m.cost);
          return '<button data-move="'+m.id+'" '+(spent||m.cost>s.focus?"disabled":"")+' class="'+(m.level?"special ":"")+(m.ultimate?"ultimate ":"")+(m.rank===5?"mastered ":"")+(repeated?"read":"")+'">'+
            '<i style="background-position:'+((i%3)*50)+'% '+[0,45,91][Math.floor(i/3)]+'%"></i><b>'+K.esc(m.name)+(m.rank?' · '+n(m.rank):'')+'</b><small>'+
            (spent?"استفاده شده":repeated?"حریف می‌خونه!":m.vs.length===3?"علیه همه":"علیه "+m.vs.map(x=>intents[x]).join(" و "))+'</small>'+
            '<small><bdi dir="ltr">'+cost+'</bdi> تمرکز · '+n(repeated?0:m.points*(armed?2:1))+' امتیاز</small></button>';
        }).join("");
        dialog.querySelector("footer span").textContent=field.next ? "میدان بعدی · "+n(field.next)+" "+field.unit : s.level<140 ? "توانایی بعدی · سطح "+n((Math.floor(s.level/20)+1)*20) : "همهٔ توانایی‌ها بازه";
      }
      dialog.addEventListener("cancel",e=>{if(busy)e.preventDefault()});
      dialog.addEventListener("close",()=>{fx.stop();dialog.remove();resolve()},{once:true});
      dialog.onclick=async function(e) {
        const btn=e.target.closest("button");
        if(!btn||busy)return;
        if(btn.hasAttribute("data-exit")){dialog.close();return;}
        if(btn.hasAttribute("data-boost")){armed=!armed;if(K.combatCue)K.combatCue(armed?"card":"tap");draw();return;}
        if(btn.hasAttribute("data-guide")){
          const note=dialog.querySelector(".ab-tip");
          note.classList.toggle("expanded");
          if(!note.classList.contains("expanded")){draw();return;}
          note.textContent="هر موج شامل یک ضربه، یک سپر و یک شارژ است. اگر خانهٔ سوم سپر قطعی و خانهٔ اول سپر یا ضربه است، خانهٔ اول حتماً ضربه است. ضدحرکت درست امتیاز می‌دهد. حرکت تکراری یا اشتباه یک جان می‌گیرد. ×2 فقط یک بار در هر موج قابل استفاده است و خطایش دو جان می‌گیرد. هزینهٔ تمرکز حتی با خطا اعمال می‌شود. در پایان موج دوم با حداقل یک جان به هدف برس.";
          note.textContent+=" "+state.moves.filter(m=>m.desc).map(m=>m.name+" · "+m.desc).join(" | ");
          return;
        }
        const move=btn.dataset.move;
        if(!move)return;
        busy=true;
        dialog.setAttribute("aria-busy","true");
        btn.classList.add("casting");
        try {
          state=await K.api.post("ability/move/",{token:state.token,turn:state.turn,move:move,boost:armed},btn);
          combo=state.last.points?combo+1:0;
          armed=false;
          await fx.cast(state.last.move,state.last.points,state.last.boosted,state.moves.find(m=>m.id===state.last.move));
          if(state.turn===3&&!state.done) await fx.banner("موج دوم · ×2 تازه شد");
          if(state.done) await fx.banner(state.reward?"پیروزی":"شکست");
          draw();
        } catch(err) {
          area.querySelector(".ab-line span").textContent=err.message || "دوباره امتحان کن";
        } finally {busy=false;btn.classList.remove("casting");dialog.removeAttribute("aria-busy");}
      };
      draw();
      if(dialog.showModal)dialog.showModal();else{fx.stop();dialog.remove();resolve();}
    });
  };
})(window.K);
