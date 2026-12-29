const fs=require('fs'),path=require('path'),crypto=require('crypto');
const root=path.resolve(__dirname,'../..'),out=path.resolve(process.argv[2]||path.join(root,'previews/arena'));
fs.mkdirSync(out,{recursive:true});
const manifest={},read=name=>fs.readFileSync(path.join(__dirname,name),'utf8'),asset=name=>fs.readFileSync(path.join(root,name)),staticPath='telgame_site/mini/static/';
function emit(key,data,ext='js'){
 const hash=crypto.createHash('sha256').update(data).digest('hex').slice(0,12),name=key+'-'+hash+'.'+ext;
 fs.writeFileSync(path.join(out,name),data);manifest[key]=name;return name
}
const enc=name=>asset(name).toString('base64');
for(const [id,k] of Object.entries({a:'akhgarzad',g:'almasgoon',z:'zebarjad'}))for(const x of ['','x','b']){
 const value=enc('assets/images/kaijus/'+k+(x==='b'?'_star1':x?'_exclusive':'_star5')+'.jpg');
 if(process.argv.includes('--web'))emit(id+x,Buffer.from(value,'base64'),'jpg');
 else emit(id+x,'art["'+id+x+'"]="data:image/jpeg;base64,'+value+'";')
}
const sounds=Object.fromEntries('guard drain boss whoosh rift storm nova break thunder strike_0 strike_1 strike_2 hit win'.split(' ').map(k=>[k,enc(staticPath+'sfx/'+k+'.mp3')]));
emit('audio','window.sounds='+JSON.stringify(sounds));
emit('stage',read('photo.js'));
const font=emit('font',asset('assets/fonts/Vazir-Bold.woff2'),'woff2'),bg=emit('field',asset(staticPath+'img/duel-lava.jpg'),'jpg');
fs.writeFileSync(path.join(out,'index.html'),read('template.html').replace('FONT',font).replace('url(BG','url('+bg).replace('MANIFEST',JSON.stringify(manifest)));
