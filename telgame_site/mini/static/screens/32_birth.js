/* Shared by onboarding, rewards and the cave. */
(function (K) {
  "use strict";
  function embers(n) {
    var h = "";
    for (var i = 0; i < (n || 14); i++) {
      h += '<i style="--x:' + (4 + Math.random() * 92).toFixed(1) + "%;--d:" + (4.5 + Math.random() * 5).toFixed(1) + "s;--w:-" + (Math.random() * 9).toFixed(1) +
        "s;--s:" + (2 + Math.random() * 3).toFixed(1) + "px;--dx:" + (Math.random() * 40 - 20).toFixed(0) + 'px"></i>';
    }
    return '<div class="cv-embers" aria-hidden="true">' + h + "</div>";
  }
  function firstShell() {
    var shape="M50 4C76 4 94 46 94 76c0 26-19 44-44 44S6 102 6 76C6 46 24 4 50 4z";
    return '<defs><linearGradient id="birthScale" x2="0" y2="1"><stop stop-color="#0b102b"/><stop offset=".68" stop-color="#333861"/><stop offset="1" stop-color="#8672a1"/></linearGradient>' +
      '<pattern id="birthScales" width="16" height="14" patternUnits="userSpaceOnUse"><path d="M0 0H16V14H0Z" fill="#121732"/>' +
      '<path fill="url(#birthScale)" stroke="#0a1126" stroke-width=".75" d="M-8 -3H8Q8 5 0 8Q-8 5-8-3M8-3H24Q24 5 16 8Q8 5 8-3M0 4H16Q16 12 8 15Q0 12 0 4"/></pattern>' +
      '<radialGradient id="birthRim" cx=".35" cy=".29" r=".72"><stop stop-color="#99eaff" stop-opacity=".85"/><stop offset=".4" stop-color="#68abff" stop-opacity=".07"/><stop offset=".8" stop-color="#09051d" stop-opacity=".81"/><stop offset="1" stop-color="#ff8437" stop-opacity=".74"/></radialGradient></defs>' +
      '<path d="'+shape+'" fill="url(#birthScales)"/><path d="'+shape+'" fill="url(#birthRim)" stroke="#ffce88" stroke-width="1"/>' +
      '<path d="M22 104L34 97 31 90 43 86 39 75 50 65 46 54M39 75L30 71 27 64M50 65L63 70 70 66M34 97L48 105 53 114" fill="none" stroke="#ffe49c" stroke-width="1.25" style="filter:drop-shadow(0 0 2px orange)"/>';
  }
  function eggSvg(cls, first) {
    return '<svg class="cv-eggsvg ' + (cls || "") + '" viewBox="0 0 100 124" aria-hidden="true">' +
      (first ? firstShell() : '<defs><radialGradient id="cvEg" cx="36%" cy="28%" r="78%"><stop offset="0" stop-color="#fffaf0"/><stop offset=".55" stop-color="#f0dcb8"/><stop offset="1" stop-color="#b08a5e"/></radialGradient></defs>' +
      '<path d="M50 4C76 4 94 46 94 76c0 26-19 44-44 44S6 102 6 76C6 46 24 4 50 4z" fill="url(#cvEg)"/>' +
      '<g fill="#9c7a52" opacity=".5"><circle cx="34" cy="42" r="4"/><circle cx="63" cy="30" r="2.6"/><circle cx="71" cy="63" r="5"/><circle cx="29" cy="80" r="3.2"/><circle cx="57" cy="94" r="2.4"/><circle cx="47" cy="60" r="2"/></g>' +
      '<ellipse cx="35" cy="34" rx="8" ry="15" fill="#fff" opacity=".4" transform="rotate(-22 35 34)"/>') +
      '<g class="cks" fill="none" stroke="#3a2714" stroke-width="2.8" stroke-linejoin="round" stroke-linecap="round">' +
      '<path class="ck ck1" d="M52 26l-7 11 8 7-7 10"/><path class="ck ck2" d="M46 54l-15 5 5 9-14 6M53 44l14 5-3 10 15 3"/>' +
      '<path class="ck ck3" d="M7 80l13-5 7 8 10-7 8 9 9-8 9 8 10-8 8 6 13-5"/></g></svg>';
  }
  /* shared with the Mini App's «اولین تخم» (10_home.js): o = {cls: rarity class, color: css colour
     (overrides the class), word: the light's colour in words, wordCls: its text class, intro: first line} */
  // The opening egg has its own effects. Breeding and reward eggs keep the short sequence.
  // Reuse each jagged cell boundary for both the glowing seam and the broken shell.
  function prepareShell(egg) {
    var shell=egg.querySelector(".birth-shell"), pic=shell.querySelector("img");
    var seeds=[[46,53],[60,45],[38,41],[57,61],[28,59],[70,55],[46,72],[21,40],[58,30],[31,24],[41,12],[60,9],[76,21],[85,40],[91,61],[75,72],[60,82],[39,89],[19,79],[7,65],[6,24],[85,90],[52,99],[16,97],[46,29],[30,71],[70,39]];
    var lines=["","",""], pieces=[];
    seeds.forEach(function(a,i){
      var poly=[[0,0],[100,0],[100,100],[0,100]];
      seeds.forEach(function(b,j){
        if(i===j)return;
        function side(p){return (p[0]-(a[0]+b[0])/2)*(b[0]-a[0])+(p[1]-(a[1]+b[1])/2)*(b[1]-a[1])*1.78;}
        var next=[];
        poly.forEach(function(p,k){
          var q=poly[(k+1)%poly.length],u=side(p),v=side(q);
          if(u<=0)next.push(p);
          if((u<=0)!==(v<=0))next.push([p[0]+(q[0]-p[0])*u/(u-v),p[1]+(q[1]-p[1])*u/(u-v)]);
        });
        poly=next;
      });
      var outline=[];
      poly.forEach(function(p,k){
        var q=poly[(k+1)%poly.length],dx=q[0]-p[0],dy=q[1]-p[1],x=(p[0]+q[0])/2,y=(p[1]+q[1])/2;
        var edge=x<.01||x>99.99||y<.01||y>99.99;
        var sign=Math.abs(dx)>.001?Math.sign(dx):Math.sign(dy);
        var points=[p];
        if(!edge)for(var m=1;m<8;m++){
          var t=m/8,index=sign>0?m:8-m;
          var offset=sign*(.066*Math.sin(x*3+y*5+index*index*2.7)+.035*Math.cos(index+y));
          points.push([p[0]+dx*t-dy*offset,p[1]+dy*t+dx*offset]);
        }
        outline=outline.concat(points);
        if(!edge && sign>0){
          var r=Math.hypot(x-50,y-49);
          lines[r<17?0:r<33?1:2]+="M"+points.concat([q]).map(function(z){return z[0].toFixed(2)+" "+z[1].toFixed(2);}).join("L");
        }
      });
      pieces.push({x:a[0],y:a[1],clip:"polygon("+outline.map(function(p){return p[0].toFixed(2)+"% "+p[1].toFixed(2)+"%";}).join(",")+")"});
    });
    shell.style.setProperty("--skin","url("+JSON.stringify(pic.src)+")");
    shell.insertAdjacentHTML("beforeend",'<div class="shell-light"><svg viewBox="0 0 100 100" preserveAspectRatio="none">'+lines.map(function(d,i){
      return '<path class="seam seam'+(i+1)+'" d="'+d+'"/>';
    }).join("")+'</svg></div>');
    [[46,48,-32],[58,49,61],[36,57,-113],[65,34,32],[44,71,166]].forEach(function(ray,i){
      var beam=document.createElement("i");
      beam.className="shell-beam ray"+(i<2?1:i<4?2:3);
      beam.style.cssText="left:"+ray[0]+"%;top:"+ray[1]+"%;transform:translate(-50%,-100%) rotate("+ray[2]+"deg)";
      shell.appendChild(beam);
    });
    return function(ov){
      var box=shell.getBoundingClientRect();
      pieces.forEach(function(piece){
        var bit=pic.cloneNode(false),dx=piece.x-50,dy=piece.y-50;
        bit.className="shell-piece";
        bit.style.cssText="left:"+box.left+"px;top:"+box.top+"px;width:"+box.width+"px;height:"+box.height+"px;clip-path:"+piece.clip+";transform-origin:"+piece.x+"% "+piece.y+"%";
        ov.appendChild(bit);
        var angle=Math.atan2(dy,dx),speed=box.width*(.85+Math.random()*.85),spin=(Math.random()-.5)*460;
        bit.animate([0,.15,.35,.6,.8,1].map(function(t){
          var travel=speed*t*(1.55-.55*t);
          return {offset:t,opacity:Math.min(1,(1-t)*3),transform:"translate("+Math.cos(angle)*travel+"px,"+(Math.sin(angle)*travel+box.height*(.85*t*t-.45*t))+"px) rotate("+spin*t+"deg) rotateY("+spin*t*1.5+"deg)"};
        }),{duration:540+Math.random()*110,fill:"forwards"});
      });
    };
  }
  function birthImpact(ov, egg, step, birth) {
    var rank = birth ? birth.rank : 3;
    if (document.hidden) return;
    try {
      if (K.tg && K.tg.HapticFeedback) K.tg.HapticFeedback.impactOccurred(rank < 2 ? ["light","medium","medium","heavy"][step-1] : ["medium","heavy","rigid","heavy"][step-1]);
      else if (navigator.vibrate) navigator.vibrate(rank < 2 ? [24,42,60,78][step-1] : [45,75,[90,40,85],130][step-1]);
    } catch (e) { K.haptic("hit"); }
    if (!ov.animate || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    var force = [7,12,17,21][step-1] * (.46 + rank*.18), stage = ov.querySelector(".birth-rock");
    stage.animate([0,-1,.92,-.83,.77,-.69,.55,-.49,.4,-.31,.24,-.15,.08,0].map(function (v,i) {
      return {transform:"translate("+v*force+"px,"+Math.sin(i*2.7)*Math.abs(v)*force*.86+"px) rotate("+v*force*.09+"deg) scale(1.1)"};
    }),{duration:305+step*78});
    if (step < 4) egg.querySelector(".birth-shell").animate([0,1,-.9,.75,-.6,.45,-.3,.15,0].map(function(v){
      return {transform:"translateX("+v*force*.8+"px) rotate("+v*force*.55+"deg)"};
    }),{duration:320+step*75});
    var center=egg.getBoundingClientRect(), x=center.left+center.width/2, y=center.top+center.height/2;
    var count=step===4?12+rank*8:step*(3+rank);
    if (birth && step >= 2 && rank >= 2) {
      for (var j=0;j<rank-1;j++) {
        var arc=document.createElement("i");
        arc.className="cave-arc";
        arc.style.left=x+"px"; arc.style.top=y+"px";
        ov.appendChild(arc);
        var tilt=(j*60+step*17)+"deg";
        arc.animate([.15,1,1.65].map(function(scale,k){
          return {opacity:[0,.95,0][k],transform:"translate(-50%,-50%) rotate("+tilt+") scale("+scale+")"};
        }),{delay:j*47,duration:465}).onfinish=function(){this.effect.target.remove();};
      }
    }
    for (var i=0; i<count; i++) {
      var angle=(i+Math.random())*Math.PI*2/count, d=(.5+Math.random()*.54)*(90+step*66);
      var shard=document.createElement("i");
      shard.className="birth-bit";
      shard.style.left=x+"px";shard.style.top=y+"px";
      ov.appendChild(shard);
      var vx=Math.cos(angle)*d,vy=Math.sin(angle)*d;
      var motion=shard.animate([0,.25,.5,.75,1].map(function (t) {
        return {opacity:1-t*t,transform:"translate("+vx*t+"px,"+(vy*t+120*t*t)+"px) rotate("+(angle+t*6)+"rad) scale("+(1.35-t*.66)+")"};
      }),{duration:390+Math.random()*490,easing:"ease-out"});
      motion.onfinish=function () {this.effect.target.remove();};
    }
    var wave=document.createElement("i");
    wave.className="birth-wave";wave.style.left=x+"px";wave.style.top=y+"px";ov.appendChild(wave);
    wave.animate([{transform:"scale(.25)",opacity:.94},{transform:"scale("+(1+step*.67)+")",opacity:0}],{duration:550,easing:"ease-out"}).onfinish=function(){wave.remove();};
  }
  K.crackEgg = function (o) {
    if (K.fxOff("a_hatch")) return Promise.resolve(o.first ? false : undefined);   // as if «رد کن» was tapped
    return new Promise(function (resolve) {
      var rc = o.cls || "", taps = 0, done = false;
      var ov = document.createElement("div");
      ov.className = "cv-hatch " + rc;
      if (o.first) {
        ov.classList.add("cv-origin");
        ov.style.setProperty("--origin-cave", "url(" + JSON.stringify(K.asset("img/birth_cave.webp")) + ")");
      }
      if (o.color) ov.style.setProperty("--rc", o.color);
      ov.innerHTML = '<div class="cv-hbg"></div><div class="cv-hlight"></div>' + embers(18) +
        '<div class="cv-htxt">' + K.esc(o.intro || "سه بار بزن تا بشکنه!") + '</div><button class="cv-bigegg" aria-label="بزن">' + (o.first ? '<span class="birth-shell"><img draggable="false" alt="" src="'+K.esc(K.asset("img/birth_egg.webp"))+'"></span>' : eggSvg("big", false)) + '<span class="cv-leak"></span></button>' +
        '<div class="cv-hdots"><i></i><i></i><i></i></div><button class="cv-skip">رد کن</button>';
      if (o.first) {
        ov.insertAdjacentHTML("afterbegin", '<div class="birth-rock"></div><div class="birth-sky"></div>');

        if (o.birth) {
          ov.classList.add("cave-egg","cave-"+o.birth.rarity);
          ov.style.setProperty("--aura",(.16+o.birth.rank*.17).toFixed(2));
        }
        var scatter=prepareShell(ov.querySelector(".cv-bigegg"));
        if (K.preloadSounds) ov.addEventListener("pointerdown",function () {
          K.preloadSounds(["birth_pulse","birth_rise",o.birth ? o.birth.music : "birth_anthem"]);
        },{once:true});
      }
      document.body.appendChild(ov);
      requestAnimationFrame(function () { ov.classList.add("on"); });
      var egg = ov.querySelector(".cv-bigegg"), txt = ov.querySelector(".cv-htxt"), dots = ov.querySelectorAll(".cv-hdots i");
      function finish() {
        if (done) return;
        if (o.first) {
          done=true;ov.remove();resolve(false);return;
        }
        done = true; ov.classList.add("c1", "c2", "c3", "burst");
        K.sfx("hatch"); K.haptic("ok");
        setTimeout(function () { ov.remove(); resolve(); }, 620);
      }
      egg.onclick = function () {
        if (done || taps >= 3) return;
        taps++;
        ov.classList.add("c" + taps);
        egg.classList.remove("hit"); void egg.offsetWidth; egg.classList.add("hit");
        if (dots[taps - 1]) dots[taps - 1].classList.add("on");
        if (o.first) {
          birthImpact(ov,egg,taps,o.birth);
          K.sfx("egg",0,1.08-taps*.12);
          if(taps<3) K.sfx(taps===1?"birth_pulse":"birth_rise",0,o.birth ? 1.18-o.birth.rank*.095 : 1);
          else {
            var quiet=window.matchMedia("(prefers-reduced-motion: reduce)").matches;
            txt.textContent="پوسته داره می‌شکنه!";
            ov.classList.add("breach");
            K.sfx(o.birth ? o.birth.music : "birth_anthem",0,1,o.cue);
            setTimeout(function () {
              if (done) return;
              if(!quiet && ov.animate)scatter(ov);
              birthImpact(ov,egg,4,o.birth);
              ov.classList.add("burst");
              K.sfx("hatch");
            },quiet?120:630);
            setTimeout(function () {
              if(done)return;
              done=true;ov.remove();resolve(true);
            },quiet?320:1210);
            return;
          }
        } else { K.haptic("hit"); K.sfx("egg"); }
        if (taps === 1) txt.textContent = "ترک برداشت! یه چیزی داره تکون می‌خوره…";
        else if (taps === 2) txt.innerHTML = 'یه نور <b class="' + (o.wordCls || "c-" + rc) + '"' + (o.color ? ' style="color:' + o.color + '"' : "") + ">" + K.esc(o.word || "") + "</b> از ترک‌ها بیرون می‌زنه…";
        else setTimeout(finish, 120);
      };
      if (o.batch) ov.querySelector(".cv-skip").textContent = "رد کردن همه";
      ov.querySelector(".cv-skip").onclick = finish;
    });
  }

  K.eggArt = { svg: eggSvg, embers: embers };
})(window.K);
