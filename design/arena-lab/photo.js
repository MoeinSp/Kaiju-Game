function launch(images){
 const main=document.querySelector('main'),stage=document.createElement('div'),canvas=document.createElement('canvas');
 stage.id='duel';main.prepend(stage);stage.append(canvas);
 const ctx=canvas.getContext('2d'),reduce=matchMedia('(prefers-reduced-motion:reduce)').matches;
 const cheap=lite||reduce,cap=cheap?35:88;
 let w,h,scale,frameId,startedAt,pausedAt,active=false,winner=query.get("winner")==="right"?1:0,index=-1,hit=false,prev=0;
 const paint=colors.map(c=>'#'+c.toString(16).padStart(6,'0'));
 const cards=images.map((img,i)=>{
  let card=document.createElement('div');card.className='shot';card.append(img);stage.prepend(card);
  if(shadow[i])img.style.filter='saturate(.6) hue-rotate(250deg) brightness(.8)';
  card.style.setProperty('--tone',paint[i]);return card
 });
 // Source and impact points in the original illustration, before cover cropping.
 const actors={
  ab:[[.377,.288],[.49,.47],'جرقهٔ اول','نفس برقی','گوی تندر'],
  gb:[[.36,.476],[.5,.55],'تلنگر بلوری','باران نگین','شکوفهٔ الماس'],
  zb:[[.438,.452],[.51,.56],'ضربهٔ دم','نیش سبز','گردباد برگ‌ها'],
  a:[[.701,.372],[.56,.54],'پنجهٔ گداخته','نفس خورشید','کسوف آتشین'],
  ax:[[.554,.235],[.52,.46],'بال‌های شفق','توفان شفق','فروغ قطبی'],
  g:[[.495,.294],[.49,.38],'تیغ الماس','باران بلور','فروپاشی بلور'],
  gx:[[.416,.206],[.56,.36],'شمشیر سرخ','تیغ خسوف','ماه خونین'],
  z:[[.60,.37],[.49,.49],'چنگال زمرد','گردباد زهر','خشم جنگل'],
  zx:[[.587,.367],[.5,.51],'نیش مرجان','موج اعماق','خروش اقیانوس']
 };
 const specs=kinds.map(k=>actors[k]),geom=[];
 const {sin,cos,PI,hypot}=Math,tau=2*PI;
 const clamp=x=>Math.min(1,Math.max(0,x)),ease=x=>clamp(x)**2*(3-2*clamp(x));
 const mix=(a,b,u)=>a+(b-a)*u;
 function size(){
  w=stage.clientWidth;h=stage.clientHeight;scale=Math.min(devicePixelRatio,1.65,Math.sqrt((cheap?200000:560000)/(w*h)));
  canvas.width=w*scale;canvas.height=h*scale;ctx.setTransform(scale,0,0,scale,0,0);
  cards.forEach((card,j)=>{
   const img=images[j],cw=card.clientWidth,ch=card.clientHeight,s=Math.max(cw/img.naturalWidth,ch/img.naturalHeight);
   const cx=card.offsetLeft+cw/2,cy=card.offsetTop+ch/2;
   const limit=Math.min(.5,(cw*.5-18)/(img.naturalWidth*s));
   const shift=Math.min(.5-limit,Math.max(limit-.5,specs[j][0][0]-.5));
   img.style.objectPosition=(50+(img.naturalWidth*s>cw?shift*100:0))+'% 50%';
   geom[j]=[cx,cy,img.naturalWidth*s,img.naturalHeight*s,shift*(img.naturalWidth*s-cw)]
  });
 }
 new ResizeObserver(size).observe(stage);size();
 const particles=Array.from({length:cap},(_,i)=>[cos(i*2.4),sin(i*2.4),.15+Math.random()*.85]);
 function flare(x,y,r,c,a=1){
  if(r<1)return;
  const g=ctx.createRadialGradient(x,y,0,x,y,r);g.addColorStop(0,'#fff');g.addColorStop(.14,c);g.addColorStop(1,c+'00');ctx.globalAlpha=clamp(a);ctx.fillStyle=g;ctx.fillRect(x-r,y-r,2*r,2*r);ctx.globalAlpha=1
 }
 function line(x,y,X,Y,c,d,a=1){
  ctx.globalAlpha=clamp(a);ctx.strokeStyle=c;ctx.lineWidth=d;ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(X,Y);ctx.stroke();ctx.globalAlpha=1
 }
 function ring(x,y,r,c,alpha,width=1,angle=0,len=tau){
  ctx.globalAlpha=clamp(alpha);ctx.strokeStyle=c;ctx.lineWidth=width;ctx.beginPath();ctx.arc(x,y,r,angle,angle+len);ctx.stroke();ctx.globalAlpha=1
 }
 function gate(x,y,r,c,t,n){
  if(r<3)return;
  ctx.save();ctx.translate(x,y);ctx.rotate(t);
  ring(0,0,r,c,.74,1.6);ring(0,0,r*.91,c,.45);
  for(let k=0;k<n;k++){
   ctx.rotate(tau/n);const angle=tau*2/n;
   line(r*.86,0,cos(angle)*r*.86,sin(angle)*r*.86,c,1,.6);
   line(r*.93,0,r*1.14,0,'#ffecce',1,.84);
   ring(0,0,r*1.07,c,.6,2,.03,.64*tau/n);flare(r,0,4,c)
  }
  ctx.restore()
 }
 function shard(x,y,len,rot,c){
  ctx.save();ctx.translate(x,y);ctx.rotate(rot);
  const a=len*.19;
  ctx.beginPath();ctx.moveTo(-len*.48,0);ctx.lineTo(0,-a);ctx.lineTo(len*.52,0);ctx.lineTo(-len*.14,a);ctx.closePath();
  ctx.fillStyle=c;ctx.globalAlpha=.72;ctx.fill();ctx.strokeStyle='white';ctx.lineWidth=.85;ctx.stroke();
  line(-len*.4,0,len*.52,0,'#fff',1.4);ctx.restore()
 }
 function ray(from,to,c,t,power,type){
  const [x,y]=from,dx=to[0]-x,dy=to[1]-y,len=hypot(dx,dy);
  if(len<2)return;
  ctx.save();ctx.translate(x,y);ctx.rotate(Math.atan2(dy,dx));ctx.scale(1,power);
  const hot=type==='a',crystal=type==='g';
  for(let i=0;i<4;i++)line(0,0,len,0,c,9+i*13,.24-i*.05);
  for(let k=0;k<(cheap?3:6);k++){
   ctx.beginPath();ctx.moveTo(0,0);
   for(let j=1;j<=24;j++){
    const u=j/24,v=sin(u*PI)*(sin(t*19-u*17+k)*(hot?8:14)+sin(k*14+u*68-t*35)*(crystal?7:2));
    ctx.lineTo(len*u,v)
   }
   ctx.lineWidth=k?1.6:8;ctx.strokeStyle=k<3?c:'#fff';ctx.globalAlpha=k?.74:1;ctx.stroke()
  }
  ctx.globalAlpha=1;
  for(let i=0;i<(cheap?7:15);i++){
   const u=(t*1.85+i*.618)%1,off=sin(i*7+t*9)*sin(u*PI);
   if(crystal)shard(u*len,off*23,8+u*14,0,c);
   else if(hot)flare(u*len,off*14,5+u*17,c,.8);
   else ring(u*len,off*6,4+12*u,c,.64,2,i+t*9,PI*1.2)
  }
  ctx.restore();flare(...to,28*power,c)
 }
 function slash(x,y,r,c,angle,u){
  ctx.save();ctx.translate(x,y);ctx.rotate(angle);
  const pos=r*(2*ease(u*2)-1);
  ctx.globalAlpha=clamp((1-u)*2);
  const g=ctx.createLinearGradient(-r,0,pos+1,0);g.addColorStop(0,c+'00');g.addColorStop(.8,c);g.addColorStop(1,'#fff');
  ctx.fillStyle=g;ctx.beginPath();ctx.moveTo(-r,9);ctx.quadraticCurveTo(0,-26,pos,0);ctx.quadraticCurveTo(0,0,-r,9);ctx.fill();ctx.restore()
 }
 // Each finisher follows the same impact clock as damage and sound.
 function eclipse(cx,cy,r,c,t,voidMode){
  if(r<2)return;
  ctx.save();ctx.translate(cx,cy);ctx.rotate(-.25);
  flare(0,0,r*2.35,c,.73);
  for(let n=0;n<(cheap?19:48);n++){
   const a=n*2.4+t*.6,rr=r*(1.12+.35*sin(t*8+n));
   ctx.beginPath();ctx.moveTo(cos(a)*r,sin(a)*r);
   ctx.quadraticCurveTo(cos(a+.13)*rr,sin(a+.13)*rr,cos(a+.3)*r*1.04,sin(a+.3)*r*1.04);
   ctx.lineWidth=1+n%3;ctx.strokeStyle=c;ctx.globalAlpha=.6;ctx.stroke()
  }
  ctx.globalCompositeOperation='source-over';ctx.globalAlpha=1;
  const disk=ctx.createRadialGradient(0,0,0,0,0,r);
  disk.addColorStop(0,'#04020c');disk.addColorStop(.8,voidMode?'#18082c':'#2e0d10');disk.addColorStop(.98,c);disk.addColorStop(1,'#fffada');
  ctx.beginPath();ctx.arc(0,0,r,0,tau);ctx.fillStyle=disk;ctx.fill();
  ctx.globalCompositeOperation='lighter';
  ring(0,0,r,'#fff3d4',.9,1.7);
  for(let n=0;n<3;n++){
   ctx.beginPath();ctx.ellipse(0,0,r*(1.9+n*.08),r*(.18+n*.05),0,0,PI);
   ctx.strokeStyle=n?c:'#fff';ctx.lineWidth=n?2:1;ctx.stroke();
  }
  flare(-r*.76,r*.6,r*.54,c);flare(r*.96,-r*.25,r*.65,c);ctx.restore()
 }
 function spear(x,y,angle,len,c){
  ctx.save();ctx.translate(x,y);ctx.rotate(angle);
  const a=len*.115;
  for(let s of [-1,1]){
   const g=ctx.createLinearGradient(-len,0,0,0);
   g.addColorStop(0,c+'00');g.addColorStop(.66,s===1?c:'#e7faff');g.addColorStop(1,'#fff');
   ctx.fillStyle=g;ctx.beginPath();ctx.moveTo(-len,0);ctx.lineTo(-len*.34,s*a);ctx.lineTo(0,0);ctx.closePath();ctx.fill();
   line(-len*.75,0,-len*.34,s*a,c,1,.85)
  }
  line(-len*.84,0,0,0,'white',1.2);flare(0,0,a*1.3,c);ctx.restore()
 }
 function finisher(a,pts,target,p,c,t,z){
  const [x,y]=pts[a],[X,Y]=target,kind=pair[a];
  const charge=ease(p*4),fly=ease((p-.69)/.31);
  const ox=mix(x,w*.5,charge),oy=mix(y,h*(baby[a]&&w<h?.44:.5),charge);
  const cx=mix(ox,X,fly),cy=mix(oy,Y,fly);
  const strength=charge*(1-fly*.65);
  if(p<.43)gate(x,y,z*.11*sin(PI*p/.43),c,-t*1.5,7);
  if(!strength)return;
  // Residual filaments connect the charged projectile to its source.
  if((kind==='a'||shadow[a])&&p<.78){
   const strand=sin(clamp(p/.78)*PI);
   for(let k=-1;k<=1;k++){
    ctx.beginPath();ctx.moveTo(x,y);
    ctx.quadraticCurveTo(mix(x,cx,.6)+k*z*.08,mix(y,cy,.6)+sin(k+t*7)*12,cx,cy);
    ctx.strokeStyle=c;ctx.globalAlpha=strand*.75;ctx.lineWidth=k?1:2;ctx.stroke()
   }
   ctx.globalAlpha=1;flare(x,y,18*strand,c)
  }
  if(baby[a]){
   const radius=z*strength*.147;
   flare(cx,cy,radius*1.52,c,.49);
   if(kind==='a'){
    ring(cx,cy,radius,c,.86,2);
    for(let n=0;n<8;n++){
     const angle=t*1.85+tau*n/8;
     let px=cx,py=cy;
     for(let step=1;step<=8;step++){
      let beta=angle+.22*sin(step*7.4+t*19+n),r=radius*step/8;
      const xx=cx+cos(beta)*r,yy=cy+sin(beta)*r;
      line(px,py,xx,yy,n%2?'#ff8ed9':c,1.8);px=xx;py=yy
     }
     flare(px,py,8,c)
    }
   }else if(kind==='g'){
    for(let n=0;n<9;n++){
     const angle=n*tau/9+t*2.7;
     spear(cx+radius*cos(angle),cy+radius*sin(angle),angle,radius*.98,c)
    }
   }else{
    for(let n=0;n<19;n++){
     const angle=n*2.4+t*5,r=radius*(.54+n*.042);
     ctx.save();ctx.translate(cx+cos(angle)*r,cy+sin(angle)*r*.77);
     ctx.rotate(angle+1.15);ctx.fillStyle=n%2?'#9ae846':'#00e997';ctx.beginPath();
     ctx.moveTo(-r*.21,0);ctx.quadraticCurveTo(0,-r*.22,r*.21,0);ctx.quadraticCurveTo(0,r*.16,-r*.21,0);ctx.fill();ctx.restore()
    }
   }
   flare(cx,cy,radius*.55,c)
  }else if(shadow[a]||kind==='a'){
   const r=z*strength*(.108+.045*p);
   for(let n=0;n<cap/2;n++){
    const [vx,vy,s]=particles[n],u=(s+t*.72)%1,angle=2*u;
    const dx=vx*cos(angle)-vy*sin(angle),dy=vx*sin(angle)+vy*cos(angle),rr=r+u*u*z*.46;
    line(cx+rr*dx,cy+rr*dy,cx+rr*dx+dy*13*u,cy+rr*dy-dx*13*u,c,1.6,1-u)
   }
   eclipse(cx,cy,r,c,t,shadow[a]);
   if(p>.59)for(let k=-2;k<=2;k++){
    const f=ease((p-.59-Math.abs(k)*.04)/(.41-Math.abs(k)*.04)),off=sin(f*PI)*k*z*.133;
    const px=mix(ox,X,f)+off,py=mix(oy,Y,f);
    if(f>0){line(px,py,mix(ox,px,.74),mix(oy,py,.74),c,3);flare(px,py,12,c)}
   }
  }else if(kind==='g'){
   const base=Math.atan2(Y-oy,X-ox);
   for(let n=-3;n<=3;n++){
    const phase=ease((p-.08-Math.abs(n)*.055)/.32),strike=ease((p-.65-Math.abs(n)*.035)/(.35-Math.abs(n)*.035));
    const dx=cos(base+PI/2)*z*n*.114,dy=sin(base+PI/2)*z*n*.134;
    const px=mix(ox+dx,X,strike),py=mix(oy+dy,Y,strike);
    if(phase>.02){
     const angle=Math.atan2(Y-oy-dy,X-ox-dx);
     spear(px,py,angle,z*(n?.32:.54)*phase,c);
     if(strike>0)line(ox+dx,oy+dy,px,py,c,2,1-strike)
    }
   }
   gate(cx,cy,z*.105*strength,c,t,6)
  }else{
   const spread=sin(PI*p)*z*.19;
   for(let k=0;k<3;k++){
    const end=ease((p-k*.053)/.86);
    ctx.beginPath();
    for(let n=0;n<=40;n++){
     const v=end*n/40,angle=k*tau/3+v*9-t*6;
     const r=sin(v*PI)*spread,px=mix(x,X,v)+cos(angle)*r,py=mix(y,Y,v)+sin(angle)*r*.58;
     if(!n)ctx.moveTo(px,py);else ctx.lineTo(px,py)
    }
    for(const [color,width,opacity] of [[c,12,.2],[c,4,.9],['#fff',1.4,.85]]){
     ctx.strokeStyle=color;ctx.lineWidth=width;ctx.globalAlpha=opacity;ctx.stroke()
    }
    ctx.globalAlpha=1
   }
   for(let k=0;k<12;k++){
    const angle=k*tau/12+t*1.9,r=spread*1.1;
    shard(cx+cos(angle)*r,cy+sin(angle)*r*.54,28*strength,angle+.92,c)
   }
   flare(cx,cy,34*strength,c)
  }
 }
 function fracture(x,y,z,q,c){
  for(let k=0;k<(cheap?6:11);k++){
   let px=x,py=y;
   for(let j=1;j<=8;j++){
    const a=k*2.4+sin(k*43+j*7)*.087,dist=z*.087*j*ease(q*5);
    const nx=x+dist*cos(a),ny=y+dist*sin(a);
    line(px,py,nx,ny,c,4,(1-q)*.34);
    line(px,py,nx,ny,'#fff',1.3,(1-q)**2);
    px=nx;py=ny
   }
  }
 }

 // Track the point of contact through a short hold and a heavier recoil.
 function contact(x,y,c,z,q,fin,element){
  const k=1-q,r=z*(fin?.64:.38)*Math.sqrt(q),count=cheap?10:21;
  ctx.save();ctx.translate(x,y);
  if(q<.5){
   const f=(1-2*q)**2;
   ctx.save();ctx.scale(1,.065);
   flare(0,0,z*.85,c,.84*f);
   ctx.restore();
   for(let j=0;j<count;j++){
    const [vx,vy,s]=particles[j];
    line(vx*r*.69,vy*r*.69,vx*z*s,vy*z*s,c,1+2*s,.68*f)
   }
  }
  if(!cheap){
   for(let layer=0;layer<3;layer++){
    ctx.beginPath();
    for(let n=0;n<=64;n++){
     const angle=tau*n/64;
     const radius=r*(.74+.09*layer+.023*sin(angle*11+q*12)+.037*sin(angle*7+layer));
     ctx.lineTo(cos(angle)*radius,sin(angle)*radius*.84)
    }
    ctx.lineWidth=2+layer*2;ctx.strokeStyle=c;ctx.globalAlpha=k*k*.24;ctx.stroke()
   }
   for(let j=0;j<12;j++){
    const [vx,vy,s]=particles[j];
    flare(vx*r*s,vy*r*s,z*.13*k,element==='a'?'#ff8b38':c,.18*k)
   }
  }
  ctx.restore()
 }
 // Element-specific projectiles use curved paths so the two sides don't trade identical beams.
 function special(kind,origin,end,c,z,t,f){
  const [x,y]=origin,[X,Y]=end;
  const dx=X-x,dy=Y-y,length=hypot(dx,dy)||1,ux=-dy/length,uy=dx/length;
  function point(u,offset){
   const curve=sin(u*PI)*offset;
   return [x+dx*u+ux*curve,y+dy*u+uy*curve]
  }
  if(kind==='g'){
   for(let n=-2;n<=2;n++){
    const v=ease((f-.065*Math.abs(n))/(1-.065*Math.abs(n)));
    const tip=point(v,n*z*.104),tail=point(Math.max(0,v-.16),n*z*.104);
    line(...tail,...tip,c,5,.34);
    spear(...tip,Math.atan2(tip[1]-tail[1],tip[0]-tail[0]),z*.155*clamp(v*6),c)
   }
  }else if(kind==='z'){
   for(let side of [-1,1]){
    let before=origin;
    for(let n=1;n<=24;n++){
     const u=f*n/24,pt=point(u,side*z*.13*sin(t*9-u*7));
     line(...before,...pt,c,10,.17);line(...before,...pt,c,2.4,.95);
     if(n%4===0)shard(...pt,z*.044,t+u*5,c);
     before=pt
    }
    flare(...before,z*.068,c,.83)
   }
  }else{
   ray(origin,point(f,z*.01),c,t,.64+f*.46,kind);
   if(!cheap)for(let n=1;n<=22;n++){
    const u=f*n/22,pt=point(u,z*.039*sin(n*3+t*14));
    flare(...pt,z*.063*u,c,.4)
   }
  }
 }

 const beats=document.createElement('div');beats.id='beats';beats.setAttribute('aria-hidden','true');
 for(let n=0;n<5;n++)beats.append(document.createElement('span'));
 $('round').after(beats);
 const timings=[0,1150,2150,4030,6020],lands=[600,440,1070,1120,2180];
 const tails=cards.map((_,j)=>{const tail=document.createElement("em");$("b"+j).before(tail);return tail});
 function hp(i,val){tails[i].style.width=val+"%";$('h'+i).textContent=$('b'+i).style.width=val+'%'}
 function stop(done=false){
  active=false;cancelAnimationFrame(frameId);ctx.clearRect(0,0,w,h);stage.style.transform='';cards.forEach((card,j)=>{card.style.transform='';card.style.opacity=done&&winner!==j?.21:1;card.style.filter=done&&winner!==j?'grayscale(.95)':'none';if(!done)hp(j,100);card.classList.toggle('champion',done&&winner===j)});
  cards.forEach(card=>card.classList.remove('casting'));main.classList.remove('fighting');main.classList.toggle('result',done);$('title').style.color='';$('round').textContent=done?'پایان':'آرنا';$('title').textContent=done?'پیروزی '+names[winner]:baby.every(Boolean)?'نبرد نخستین':'گسل آتش';$('sub').textContent=done?$('h'+winner).textContent+' جان باقی ماند':names.join(' و ');$('setup').hidden=$('swap').hidden=false;$('go').textContent='نبرد دوباره';
 }
 let cast=false,release=false;
 function frame(ms){
  if(!active||document.hidden)return;
  frameId=requestAnimationFrame(frame);if(ms-prev<(cheap?39:29))return;prev=ms;
  const elapsed=ms-startedAt;if(elapsed>=9500){play('win',.87);stop(true);return}
  const i=timings.reduce((last,v,j)=>elapsed>=v?j:last,0),fin=i===4,a=fin?winner:i%2,b=1-a,u=elapsed-timings[i],d=u-lands[i],t=elapsed/1000;
  if(i!==index){
   if(!reduce)$('title').animate?.([{opacity:0,transform:'translateY(8px)'},{opacity:1,transform:'none'}],{duration:270});
   index=i;hit=cast=release=false;
   for(let n=0;n<5;n++)beats.children[n].style.background=n<=i?paint[n===4?winner:n%2]:'#ffffff33';
   cards.forEach((card,j)=>card.classList.toggle('casting',j===a));
   main.style.setProperty('--active',paint[a]);$('title').textContent=shadow[a]&&fin?'شکاف سایه':specs[a][2+(i>>1)];$('title').style.color=paint[a];
   $('sub').textContent=fin?names.join(' در برابر '):names[a];$('round').textContent=fin?'پایانی':'راند '+(1+(i>>1));
   play(i<2?'whoosh':fin?'rift':pair[a]==='a'?'nova':'storm',.8);
  }
  if(!cast&&i>=2&&u>430){cast=true;play(fin?'nova':'whoosh',fin?.68:1.04,.45)}
  if(fin&&!release&&u>1390){release=true;play(shadow[a]?'rift':pair[a]==='g'?'guard':pair[a]==='z'?'drain':'thunder',.87,.55)}
  if(d>=0&&!hit){
   if(!reduce){
    cards[b].animate?.([{filter:'brightness(1.6) contrast(1.25)'},{filter:'none'}],{duration:fin?240:150});
    $('h'+b).animate?.([{color:'#ff5148',transform:'scale(1.36)'},{transform:'scale(1)'}],{duration:390});
   }
   hit=true;hp(b,[74,68,31,25,0][i]);play('strike_'+i%3,baby[a]?1.09:.82);play(fin?'thunder':'hit',baby[a]?1.05:.85,baby[a]?.32:.54);if(fin&&!baby[a])play(pair[a]==='g'?'break':pair[a]==='z'?'storm':'nova',.64)}
  const z=Math.min(w,h),p=Math.min(1,u/lands[i]),q=Math.max(0,d/(fin?1120:650)),shock=d<0?0:Math.exp(-q*7)*ease(d/86),power=fin?1.48:1;
  const wide=Math.abs(geom[0][0]-geom[1][0])>2,pts=[],targets=[];
  ctx.clearRect(0,0,w,h);ctx.globalCompositeOperation='lighter';
  cards.forEach((card,j)=>{
   const [cx,cy,iw,ih,shift]=geom[j];
   const lead=a===j,dir=j?1:-1;
   const pull=sin(PI*clamp(p*2.1)),push=ease((p-.34)*1.8)*(1-ease(q*1.34));
   const kick=lead?(push*.048-pull*.028):0;
   const move=reduce?0:dir*(kick-(j===b?shock*.058:0))*z;
   const zoom=reduce?1:1.025+.15*(1-ease(elapsed/510))+.014*(1+sin(t*2+j))+(lead?.128*push:0)+(j===b?.135*shock:0)+.07*sin(PI*p);
   const drift=reduce?0:z*.047*(a?1:-1)*sin(PI*p);
   const dx=wide?-move-drift:0,dy=wide?0:move+drift;
   card.style.transform='translate('+dx+'px,'+dy+'px) scale('+zoom+')';
   card.style.opacity=fin&&d>0&&j===b?1-.79*ease(q*1.65):lead?1:1-.33*sin(PI*p);
   const point=([x,y])=>[cx+dx+((x-.5)*iw-shift)*zoom,cy+dy+(y-.5)*ih*zoom];
   pts.push(point(specs[j][0]));targets.push(point(specs[j][1]));
  });
  if(!reduce)stage.style.transform='translate('+sin(t*136)*shock*6*power+'px,'+cos(t*90)*shock*4*power+'px)';
  const [x,y]=pts[a],[X,Y]=targets[b],c=paint[a];
  if(reduce){if(shock>.1)flare(X,Y,45,c,.48*shock);return}
  for(let n=0;n<cap/2;n++){
   const [vx,vy,s]=particles[n],px=w*(vx+.98)*.51+sin(t*2+n)*8,py=(h*(1.4+vy*.38)-t*s*41+h)%h;
   line(px,py,px+1,py+s*4,paint[py<h*.5?1:0],1.6,s*.86)
  }
  if(fin&&d<0){
   ctx.save();ctx.globalCompositeOperation='source-over';
   const shade=ctx.createRadialGradient(w/2,h/2,z*.06,w/2,h/2,Math.max(w,h)*.6);
   shade.addColorStop(0,'#03020caa');shade.addColorStop(1,'#03020c55');
   ctx.fillStyle=shade;ctx.globalAlpha=sin(p*PI);ctx.fillRect(0,0,w,h);ctx.restore()
  }
  if(d<0){
   if(fin){
    finisher(a,pts,targets[b],p,c,t,z);
   }else if(i>=2){
    let f=ease((p-.36)/.64);
    gate(x,y,z*.126*ease(p*3),c,t*2,pair[a]==='g'?6:8);
    flare(x,y,12+36*p,c);
    if(f>0)special(pair[a],[x,y],[X,Y],c,z,t,f)
   }else{
    const f=p**3,angle=Math.atan2(Y-y,X-x);
    flare(x,y,22+25*sin(p*PI),c);
    for(let n=-1;n<=1;n++){
     let px=mix(x,X,f)+n*sin(f*PI)*z*.18,py=mix(y,Y,f);
     line(mix(x,X,f*.68)+n*sin(f*.68*PI)*z*.18,mix(y,Y,f*.68),px,py,c,3,p);
     if(pair[a]==='g')shard(px,py,42,angle,c);else flare(px,py,16+p*10,c)
    }
   }
  }else if(q<1){
   contact(X,Y,c,z,q,fin,pair[a]);
   flare(X,Y,z*.40*Math.exp(-q*6)*power,c,.8);
   const r=z*.5*Math.sqrt(q)*power;
   ring(X,Y,r,c,(1-q)*.86,1+3*(1-q));ring(X,Y,r*.88,'#fff',.4*(1-q));
   for(const [vx,vy,s] of particles){
    let endX=X+r*vx*s*1.6,endY=Y+r*vy*s*1.6+85*q*q;
    line(endX,endY,endX-vx*16*s,endY-vy*16*s,c,1+2*s,1-q)
   }
   if(i<2)for(let k=-1;k<=1;k++)slash(X,Y+k*15,z*.4,c,a?.71:-.69,q);
   if(fin)fracture(X,Y,z,q,c);
   if(fin||pair[a]==='g')for(let k=0;k<12;k++){
    const ang=k*2.4,dist=r*(.5+k%4*.19);
    shard(X+cos(ang)*dist,Y+sin(ang)*dist,34*(1-q),ang+q*3,c)
   }
   if(q<.88){
    ctx.save();ctx.globalCompositeOperation='source-over';ctx.globalAlpha=clamp(2-q*2.3);
    ctx.font='bold '+(fin?35:26)+'px v, sans-serif';ctx.direction='ltr';ctx.textAlign='center';ctx.lineWidth=5;ctx.strokeStyle='#100c1d';ctx.fillStyle=fin?'#ffcd76':'#fff';
    const dmg='−'+[26,32,43,43,winner?25:31][i]+'%',tx=Math.min(w-50,Math.max(50,X+(X>w*.5?-1:1)*z*.23)),ty=Y+35-58*q;
    ctx.strokeText(dmg,tx,ty);ctx.fillText(dmg,tx,ty);ctx.restore()
   }
  }
 }
 $('swap').onclick=()=>{winner=1-winner;stop();$('sub').textContent='برندهٔ بعدی · '+names[winner]};
 $('go').disabled=false;
 $('go').onclick=async()=>{
  if(active){stop();return}
  $('setup').hidden=$('swap').hidden=true;$('go').disabled=true;await audio();$('go').disabled=false;active=true;index=-1;pausedAt=0;startedAt=performance.now();$('go').textContent='توقف';cards.forEach((c,j)=>{c.classList.remove('champion');c.style.filter='none';c.style.opacity=1;hp(j,100)});main.classList.remove('result');main.classList.add('fighting');play('boss',baby.some(Boolean)?.93:.7,.36);frameId=requestAnimationFrame(frame)
 };
 document.addEventListener('visibilitychange',()=>{if(document.hidden){cancelAnimationFrame(frameId);pausedAt=performance.now();ac?.suspend()}else if(active){startedAt+=performance.now()-pausedAt;ac?.resume();frameId=requestAnimationFrame(frame)}});
}
