(function(K){
  "use strict";
  const games={random:"شانسی",aim:"نشانه‌گیری",orbit:"قفل مداری",slash:"برش شهاب"};
  const desc={aim:"هدف متحرک",orbit:"توقف عقربه",slash:"برش در جهت فلش",random:"یکی از سه بازی"};
  const picture=g=>K.asset(g==="random"?"img/duel-champion.jpg":"img/trial_"+g+"_t.jpg");
  const esc=K.esc,n=K.n;
  K.hub("battle",{id:"contest",title:"نبرد رکوردی",sub:"دو نفره یا چندنفره · با جایزه",icon:"target",
    color:"#6ceadc",go:"contest",order:59,img:picture("orbit")});
  K.onLink.push(go=>{
    if(go==="contest"||/^contest_(aim|orbit|slash)$/.test(go))return K.go("contest",{game:go.split("_")[1]});
    const m=/^trial_([a-f0-9]{12})$/i.exec(go);
    if(m)K.go("contest",{code:m[1]});
  });
  const button=(act,text,style="")=>'<button class="rc-btn '+style+'" data-rc="'+act+'">'+text+'</button>';
  function outcome(m){
    if(m.result)return {win:"بردی",loss:"رتبهٔ "+n(m.me.rank),draw:"اول مشترک"}[m.result];
    if(!m.me)return "دعوت به رقابت";
    if(m.waiting)return m.players.length===1?"منتظر رقیب":"دعوت بازه";
    if(m.me.done)return "منتظر ثبت رکوردها";
    return "در حال رقابت";
  }
  function row(p,final){
    const status=final&&!p.done?"بازی رو تموم نکرد":p.done?"پایان · زنجیره "+n(p.best):p.started?n(p.lives)+" جان · موج "+n(p.wave+1):"آماده";
    return '<li class="rc-rank'+(p.mine?' mine':'')+'"><i>'+n(p.rank)+'</i><span><bdi>'+esc(p.name)+'</bdi>'+
      (p.mine?' · تو':'')+(p.host?' · میزبان':'')+'<small>'+status+'</small></span><b>'+n(p.score)+'</b></li>';
  }
  function send(m){
    if(K.tg?.switchInlineQuery&&K.tg.initData&&K.tg.isVersionAtLeast?.("6.7")){
      try{K.tg.switchInlineQuery("trial_"+m.code,["users","groups","supergroups"]);return}catch(_){}
    }
    const href="https://t.me/share/url?url="+encodeURIComponent(m.link)+"&text="+
      encodeURIComponent("رکوردم رو توی "+games[m.game]+" می‌زنی؟ 3 جان داری، تا هر جا بتونی ادامه بده! کد "+m.code);
    if(K.tg?.openTelegramLink&&K.tg.initData)K.tg.openTelegramLink(href);
    else window.open(href,"_blank","noopener");
  }
  K.screen("contest",{title:"نبرد رکوردی",tab:"battle",async render(root,params,ctx){
    let game=Object.hasOwnProperty.call(games,params.game)?params.game:"random",capacity=2,match=null,busy=false,poll=null,confirm="",last="";
    const code=params.code||"";
    const path="contest/"+(code?"?code="+encodeURIComponent(code):"");
    const go=c=>K.go("contest",{code:c});
    const size=()=>capacity===2?'<b>دو نفره</b>'+button("crowd","تبدیل به چندنفره","wide"):
      '<b>چندنفره</b>'+button("less","−")+'<strong>'+n(capacity)+' نفر</strong>'+button("more","+")+button("duo","دو نفره","wide");
    function lobby(matches){
      root.innerHTML='<section class="rc-page"><div class="rc-intro"><b>رکوردت رو به چالش بکش</b>'+
        '<p>هر نفر 3 جان داره. هر موج سریع‌تر و سخت‌تر می‌شه. مسیر برای همه یکیه، اسکیل‌ها خاموشن. هم‌زمان یا جدا بازی کنین و بالاترین امتیاز رو بگیرین.</p></div>'+
        '<div class="rc-grid">'+Object.keys(games).map(g=>'<button data-rc="pick" data-game="'+g+'" aria-pressed="'+(game===g)+
        '"><img alt="" src="'+esc(picture(g))+'"><b>'+games[g]+'</b><small>'+desc[g]+'</small></button>').join("")+'</div>'+
        '<div class="rc-size">'+size()+'</div>'+
        button("create","ساخت اتاق و دعوت","main")+
        '<div class="rc-code"><input dir="ltr" maxlength="12" placeholder="کد دعوت" aria-label="کد دعوت" autocomplete="off" spellcheck="false">'+button("open","ورود با کد")+'</div>'+
        '<p>برد مثل تف‌بازی جایزه داره و توی همون سقف روزانه و جدول هفتگی حساب می‌شه. هزینه و کاپ نداره. دعوت‌ها و نتایج تا 24 ساعت بعد از آخرین بازی می‌مونن.</p>'+
        '<h3>مسابقه‌های من</h3>'+matches.map(m=>'<button class="rc-row" data-rc="room" data-code="'+m.code+'"><span>'+
        games[m.game]+' · '+n(m.players.length)+' از '+n(m.capacity)+' نفر<small>'+outcome(m)+' · '+m.code+'</small></span><b>'+n(m.me.score)+' امتیاز'+'</b></button>').join("")+
        (matches.length?"":'<p>هنوز مسابقه‌ای نداری.</p>')+'</section>';
    }
    function room(m){
      match=m;
      const host=m.me?.host&&m.waiting;
      const filled=m.players.length;
      root.innerHTML='<section class="rc-page"><div class="rc-room"><img src="'+esc(picture(m.game))+'" alt=""><h2>'+games[m.game]+
        '</h2><strong>'+outcome(m)+'</strong><div class="rc-meta"><span>'+n(filled)+' از '+n(m.capacity)+' نفر</span><span>'+
        (m.result?"نتیجهٔ نهایی":"رکورد فعلی")+' · '+n(m.players[0].score)+'</span></div></div>'+
        (!m.me?button("join","قبول دعوت","main"):!m.me.done&&!m.result?button("play",m.me.started?"ادامهٔ رقابت":"ورود به میدان","main"):"")+
        (m.link?'<div class="rc-code"><b dir="ltr">'+m.code+'</b>'+button("copy","کپی کد")+'</div>'+button("share","دعوت در تلگرام"):"")+
        (m.result?K.winPrize(m).map(x=>'<div class="rc-prize">'+x+'</div>').join(""):"")+
        (host&&m.capacity===2?button("many","تبدیل به چندنفره"):host&&filled===1?button("two","تبدیل به دو نفره"):"")+
        (host&&filled>1?button("seal",confirm==="seal"?"تأیید بستن ورود":"بستن ورود با همین "+n(filled)+" نفر"):"")+
        '<h3>جدول '+(m.result?"نهایی":"رقابت")+'</h3><ol class="rc-board">'+m.players.map(p=>row(p,!!m.result)).join("")+'</ol>'+
        '<p>هر نفر یک فرصت داره. 3 خطا یا 2 دقیقه بی‌حرکتی بعد از شروع، بازی رو تموم می‌کنه. موج‌ها تموم نمی‌شن، فقط سخت‌تر می‌شن و هیچ اسکیل یا پژوهشی اثر نداره.'+
        (m.waiting?' برای نتیجهٔ نهایی اتاق باید پر بشه، میزبان ورود رو ببنده، یا همه تموم کنن و 30 دقیقه خبری نشه.':'')+'</p>'+
        '<div class="rc-code">'+button("home","همهٔ مسابقه‌ها")+
        (host&&filled===1?button("cancel",confirm==="cancel"?"تأیید لغو":"لغو دعوت","danger"):m.me&&!m.me.done&&!m.result?
         button("finish",confirm==="finish"?"تأیید پایان":"پایان با همین امتیاز","danger"):"")+'</div></section>';
    }
    async function read(){
      clearTimeout(poll);
      if(!ctx.alive()||busy)return;
      if(document.hidden){poll=setTimeout(read,5000);return}
      try{
        const data=await K.api.get(path);
        if(!ctx.alive()||busy)return;
        if(!code){lobby(data.matches);return}
        const fresh=JSON.stringify(data.match);
        if(fresh!==last){last=fresh;room(data.match)}
        if(!match.result&&match.me)poll=setTimeout(read,5000);
      }catch(err){
        if(!ctx.alive()||busy)return;
        const offline=!err.status||err.status>=500;
        if(offline&&match){poll=setTimeout(read,5000);return}   // a short drop must not wipe the room
        root.innerHTML='<div class="rc-page"><p>'+esc(err.message)+'</p>'+(offline?button("retry","تلاش دوباره","main"):"")+button("home","همهٔ مسابقه‌ها")+'</div>';
      }
    }
    root.onclick=async e=>{
      const b=e.target.closest("[data-rc]");
      if(!b||busy)return;
      const act=b.dataset.rc;
      if(act==="less"||act==="more"){
        capacity=Math.min(10,Math.max(3,capacity+(act==="more"?1:-1)));
        root.querySelector(".rc-size").innerHTML=size();return;
      }
      if(act==="crowd"||act==="duo"){
        capacity=act==="crowd"?10:2;
        root.querySelector(".rc-size").innerHTML=size();return;
      }
      if(act==="pick"){
        game=b.dataset.game;
        root.querySelectorAll("[data-game]").forEach(el=>el.setAttribute("aria-pressed",String(el===b)));return;
      }
      if(act==="retry")return read();
      if(act==="home")return K.replace("contest",{});
      if(act==="room")return go(b.dataset.code);
      if(act==="share")return send(match);
      if(act==="copy"){
        try{await navigator.clipboard.writeText(match.code);K.toast("کد کپی شد","ok")}
        catch(_){window.prompt("کد دعوت",match.code)}
        return;
      }
      if(act==="open"){
        const c=root.querySelector("input").value.trim().toLowerCase();
        if(!/^[a-f0-9]{12}$/.test(c))return K.toast("کد 12 حرفی دعوت رو وارد کن.","err");
        return go(c);
      }
      if((act==="cancel"||act==="seal"||act==="finish")&&confirm!==act){confirm=act;room(match);return}
      busy=true;clearTimeout(poll);b.disabled=true;
      try{
        if(act==="play"){await K.playContest(match);if(ctx.alive())ctx.reload();return}
        const resize=act==="many"||act==="two";
        const data=await K.api.post("contest/change/",{action:resize?"resize":act,game,code,capacity:act==="many"?10:act==="two"?2:capacity});
        if(!ctx.alive())return;
        if(act==="create")go(data.match.code);
        else if(data.cancelled)K.replace("contest",{});
        else ctx.reload();
      }catch(_){if(ctx.alive())poll=setTimeout(read,1500)}
      finally{busy=false;b.disabled=false}
    };
    return read();
  }});
})(window.K);
