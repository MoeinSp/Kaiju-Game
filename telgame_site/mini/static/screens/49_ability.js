(function(K) {
  "use strict";
  const intents = {strike:"ضربه", shield:"سپر", charge:"شارژ"};
  const symbols = {guard:"◈",bait:"⤴",spark:"ϟ",mirror:"◉",break:"⚔",drain:"✧",storm:"✹",nova:"✺",rift:"⌛"};
  const n = K.n;
  function prize(r) {
    if (!r) return "پاداش اضافه نگرفتی. نتیجهٔ اصلی حفظ شد.";
    if (r.kind === "retry") return r.energy ? "یک انرژی گرفتی؛ دوباره تلاش کن!" : "انرژی‌ات از قبل پره.";
    if (r.dust) return n(r.dust)+" خاکهٔ فلز";
    if (r.minutes) return "کارت سرعت "+n(r.minutes)+" دقیقه‌ای";
    const title = r.kind === "bonus" ? n(r.percent)+"٪ لوت بیشتر" :
      r.kind === "salvage" ? "نبرد رو باختی ولی لوت رو گرفتی!" : "پاداش تلاش";
    const amounts=[r.coins && n(r.coins)+" طلا", r.dna && n(r.dna)+" DNA"].filter(Boolean);
    return title+" · "+(amounts.join(" و ") || "لوت قابل پرداختی نبود");
  }
  function portrait(w, side) {
    return '<figure class="ab-'+side+'">'+(w.img?'<img alt="" src="'+K.esc(w.img)+'">':'<strong>⚔</strong>')+
      '<figcaption>'+K.esc(w.name || (side==="me"?"کایجوی من":"حریف"))+'</figcaption></figure>';
  }
  K.abilityDuel = function(state, fight) {
    if (!state) return K.duel(fight);
    return new Promise(function(resolve) {
      const dialog=document.createElement("dialog");
      dialog.className="ab-stage";
      dialog.dir="rtl";
      dialog.setAttribute("aria-label","دوئل ابیلیتی");
      dialog.innerHTML='<header><b>دوئل ابیلیتی</b><span>نبرد اصلی · '+(state.main?"برد":"باخت")+'</span></header>'+
        '<div class="ab-scene">'+portrait(fight.me,"me")+portrait(fight.foe,"foe")+'<i>VS</i></div>'+
        '<section aria-live="polite"></section><div class="ab-actions"></div><footer><button data-exit>رد کردن دوئل</button><span>فقط برای پاداش اضافه</span></footer>';
      document.body.appendChild(dialog);
      const area=dialog.querySelector("section"), buttons=dialog.querySelector(".ab-actions"), scene=dialog.querySelector(".ab-scene");
      let busy=false;
      function draw() {
        const s=state;
        const msg=s.last ? (s.last.points ? "موفق · "+n(s.last.points)+" امتیاز" : "ضدحرکت اشتباه") : "هدف · "+n(s.goal)+" امتیاز در "+n(s.rounds)+" نوبت";
        area.innerHTML='<div class="ab-line"><b>امتیاز '+n(s.score)+' از '+n(s.goal)+'</b><span>'+msg+'</span></div>'+
          '<div class="ab-meter"><i style="width:'+Math.min(100,s.score*100/s.goal)+'%"></i></div>';
        if(s.done) {
          area.innerHTML+='<h2>'+(s.reward?"دوئل رو بردی!":"دوئل رو باختی")+'</h2><p>'+prize(s.reward)+'</p>';
          buttons.innerHTML="";
          dialog.querySelector("footer").innerHTML='<button data-exit>نمایش نتیجهٔ اصلی</button>';
          return;
        }
        area.innerHTML+='<div class="ab-intent"><b>نوبت '+n(s.turn+1)+' · حریف: '+intents[s.incoming[0]]+'</b><span>'+
          (s.incoming[1]?"بعدی: "+intents[s.incoming[1]]:"آخرین حرکت")+'</span></div>'+
          '<div class="ab-line"><span>ضدحرکت رو انتخاب کن</span><b>تمرکز '+n(s.focus)+' از ۳</b></div>';
        buttons.innerHTML=s.moves.map(function(m) {
          const cost=m.cost>0?"مصرف "+n(m.cost):"شارژ "+n(-m.cost);
          return '<button data-move="'+m.id+'" '+(m.cost>s.focus?"disabled":"")+' class="'+(m.level?"special":"")+'">'+
            '<b>'+symbols[m.id]+' '+m.name+'</b><small>علیه '+m.vs.map(x=>intents[x]).join("، ")+'</small>'+
            '<small>'+cost+' · '+n(m.points)+' امتیاز</small></button>';
        }).join("");
        dialog.querySelector("footer span").textContent=s.level<140 ? "توانایی بعدی · سطح "+n((Math.floor(s.level/20)+1)*20) : "همهٔ توانایی‌ها بازه";
      }
      function impact(id, hit) {
        const reduce=matchMedia("(prefers-reduced-motion: reduce)").matches;
        if(K.haptic) K.haptic(hit?"ok":"");
        if(K.sfx) K.sfx(hit?"hit":"error");
        if(reduce || !scene.animate) return;
        const target=scene.querySelector(hit?".ab-foe":".ab-me");
        const actor=scene.querySelector(hit?".ab-me":".ab-foe");
        const dir=hit?-1:1;
        actor.animate([{transform:"none"},{transform:"translateX("+(dir*18)+"%) scale(1.09)"},{transform:"none"}],390);
        target.animate([{transform:"none",opacity:1},{transform:"translateX("+(dir*6)+"%) rotate(3deg)",opacity:.4},{transform:"none",opacity:1}],{duration:270,delay:150});
        const hue={guard:181,bait:47,spark:53,mirror:284,break:18,drain:135,storm:215,nova:324,rift:259}[id];
        const color=hit?"hsl("+hue+" 100% 72%)":"#ff8b89";
        const ring=document.createElement("div");
        ring.className="ab-ring";
        ring.style.left=hit?"25%":"75%";
        ring.style.color=color;
        scene.appendChild(ring);
        ring.animate([{transform:"scale(.15)",opacity:1},{transform:"scale(1.7)",opacity:0}],{delay:110,duration:450}).onfinish=()=>ring.remove();
        for(let i=0;i<14;i++){
          const ray=document.createElement("span");
          ray.className="ab-ray";
          ray.style.background=color;
          ray.style.left=ring.style.left;
          const angle=(360*i/14)+"deg";
          scene.appendChild(ray);
          ray.animate([{transform:"rotate("+angle+") translateX(4px)",opacity:1},
            {transform:"rotate("+angle+") translateX("+(40+27*(i%3))+"px)",opacity:0}],
            {duration:420,delay:125}).onfinish=()=>ray.remove();
        }
        const burst=document.createElement("em");
        burst.textContent=hit?symbols[id]:"×";
        burst.style.color=color;
        scene.appendChild(burst);
        burst.animate([{transform:"scale(.25)"},{transform:"translateX("+dir*65+"px) scale(1.5)",opacity:1},{transform:"translateX("+dir*80+"px) scale(2)",opacity:0}],450).onfinish=()=>burst.remove();
      }
      dialog.addEventListener("cancel",e=>{if(busy)e.preventDefault()});
      dialog.addEventListener("close",()=>{dialog.remove();resolve()},{once:true});
      dialog.onclick=async function(e) {
        const btn=e.target.closest("button");
        if(!btn||busy)return;
        if(btn.hasAttribute("data-exit")){dialog.close();return;}
        const move=btn.dataset.move;
        if(!move)return;
        busy=true;
        try {
          state=await K.api.post("ability/move/",{token:state.token,turn:state.turn,move:move},btn);
          impact(move,state.last.points);
          draw();
        } catch(err) {
          area.querySelector(".ab-line span").textContent=err.message || "دوباره امتحان کن";
        } finally {busy=false;}
      };
      draw();
      if(dialog.showModal)dialog.showModal();else{dialog.remove();resolve();}
    });
  };
})(window.K);
