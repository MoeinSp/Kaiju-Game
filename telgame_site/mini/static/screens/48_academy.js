(function(K){
  "use strict";
  const n=K.n,esc=K.esc;
  const targets={strike:"ضربه",shield:"سپر",charge:"شارژ"};
  const price=p=>K.ic("coin")+n(p[0])+" · "+K.ic("dna")+n(p[1])+" · "+K.ic("skill_stone")+n(p[2]);
  K.openAcademy=async function(id, study=false){
    let d;
    try{d=await K.api.get("ability/academy/"+(id?"?id="+Number(id):""));}catch(e){return;}
    const sheet=K.sheet('<div class="grab"></div><div class="ab-school"></div>');
    const root=sheet.querySelector(".ab-school");
    root.style.setProperty("--icons",'url("'+K.asset("img/duel-skills.jpg")+'")');
    let draft=d.deck.slice(),busy=false,confirm="";
    const pick=(key)=>d.items.find(x=>x.id===key);
    function draw(){
      const rows=study?d.studies:d.items;
      const cards=rows.map((x,i)=>{
        const locked=study?d.lab<x.need:x.level>d.level;
        const key=x.key||x.id,chosen=draft.includes(x.id);
        const info=study?"آزمایشگاه "+n(x.need):"سطح "+n(x.level)+" · رتبه "+n(x.rank)+" از 5";
        const detail=study?"":'<small>'+x.vs.map(v=>targets[v]).join(" / ")+" · "+n(x.points)+" امتیاز · "+(x.cost>0?"مصرف ":"بازیابی ")+n(Math.abs(x.cost))+" تمرکز</small>";
        const buy=locked?"قفل":x.owned?"پژوهش شد":x.blocked?"نیاز به بیداری باستانی":!x.price?"رتبه کامل":
          '<button data-buy="'+i+'">'+(confirm===key?"تأیید پرداخت":study?"پژوهش":"ارتقا")+" · "+price(x.price)+'</button>';
        return '<article class="'+(chosen&&!study?"chosen":"")+'"><div class="ms-row">'+
          (study?"":'<i style="background-position:'+((x.icon%3)*50)+'% '+[0,45,91][Math.floor(x.icon/3)]+'%"></i>')+
          '<div><b>'+esc(x.name)+'</b><small>'+info+(x.ultimate?" · نهایی":"")+'</small></div>'+
          (study||locked?"":'<button data-pick="'+x.id+'">'+(chosen?"✓ حذف":"انتخاب")+'</button>')+
          '</div>'+detail+'<p>'+esc(x.desc)+'</p>'+buy+'</article>';
      }).join("");
      root.innerHTML='<header><b>'+esc(d.name)+' · سطح '+n(d.level)+'</b><small>'+K.ic("skill_stone")+' '+n(d.stones)+' · '+K.ic('coin')+n(d.coins)+' · '+K.ic('dna')+n(d.dna)+'</small>'+
        '<div class="ms-row"><button data-tab="0" aria-pressed="'+(!study)+'">مهارت‌ها</button><button data-tab="1" aria-pressed="'+study+'">علوم رزمی</button></div>'+
        (study?"":'<button class="ms-save" data-save>ذخیرهٔ ترکیب · '+n(draft.length)+' از '+n(d.deck.length)+'</button>')+'</header>'+
        '<p>'+(study?"پژوهش آنی برای همهٔ کایجوها · آزمایشگاه سطح "+n(d.lab):
        "حداکثر 4 مهارت و یک نهایی. یک ضدشارژ نگه دار. نهایی یک بار در هر دوئل قابل استفاده است.")+'</p>'+
        '<details><summary>راهنمای ارتقا و سنگ مهارت</summary>برد دوئل یک سنگ، باس سیاه‌چال سه سنگ، صندوق مأموریت و جایزهٔ روزانهٔ رویداد هر کدام دو سنگ دارند. هر چه سطح مهارت بالاتر باشد، ارتقای آن گران‌تر است. رتبهٔ 2 یک امتیاز، رتبهٔ 3 بازیابی یک تمرکز در موفقیت، رتبهٔ 4 کاهش یک واحد هزینه و رتبهٔ 5 یک امتیاز دیگر و جلوهٔ ویژه می‌دهد. ارتقا فقط برای همین کایجو است.</details>'+cards;
    }
    root.onclick=async function(e){
      const b=e.target.closest("button");if(!b||busy)return;
      const o=b.dataset;
      if(o.tab!==undefined){study=o.tab==="1";confirm="";draw();return;}
      if(o.pick){
        const m=pick(o.pick);
        if(draft.includes(m.id))draft=draft.filter(k=>k!==m.id);
        else{
          if(m.ultimate)draft=draft.filter(k=>!pick(k).ultimate);
          else if(draft.filter(k=>!pick(k).ultimate).length>=4)return K.toast("اول یک مهارت رو حذف کن.","err");
          draft.push(m.id);
        }
        confirm="";draw();return;
      }
      const body={id:d.id};
      if(o.save!==undefined)Object.assign(body,{action:"deck",deck:draft});
      else{
        const x=(study?d.studies:d.items)[+o.buy];
        if(!x)return;
        if(confirm!==(x.key||x.id)){confirm=x.key||x.id;draw();return;}
        Object.assign(body,{action:study?"study":"rank",key:confirm,price:x.price,rank:x.rank});
      }
      busy=true;
      try{
        d=await K.api.post("ability/change/",body,b);
        if(body.action==="deck")draft=d.deck.slice();
        K.combatCue(body.action==="deck"?"equip":"research");
        K.toast(body.action==="deck"?"ترکیب ذخیره شد":"ارتقا انجام شد","ok");
      }catch(err){}finally{busy=false;confirm="";draw();}
    };
    draw();
  };
})(window.K);
