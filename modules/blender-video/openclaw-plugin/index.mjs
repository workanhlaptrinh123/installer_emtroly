import fs from 'node:fs/promises';
import path from 'node:path';
import {spawn} from 'node:child_process';
const aliases=/^\/?(?:blendervideo|vdblender|blender)(?:\s+([\s\S]+))?$/i;
export default function register(api){
  api.registerCommand({name:'blendervideo', aliases:['vdblender','blender'], description:'Dựng video 10 giây bằng Blender', async handler(ctx){
    const text=String(ctx?.message?.text||ctx?.text||'').trim(); const m=text.match(aliases); const prompt=m?.[1]||'';
    const input=ctx?.media?.[0]?.path||ctx?.attachments?.[0]?.path;
    if(!input) return {text:'Anh gửi kèm một video người thật rồi nhắn /blendervideo nhé.'};
    const local=process.env.LOCALAPPDATA||process.env.HOME; const cli=path.join(local,'EmTroLy','Apps','blender-video','blender_app','cli.py');
    const out=path.join(local,'EmTroLy','Apps','blender-video','output',`blendervideo-${Date.now()}.mp4`); await fs.mkdir(path.dirname(out),{recursive:true});
    await new Promise((resolve,reject)=>{const p=spawn(process.env.PYTHON||'python',[cli,'--input-video',input,'--output',out,'--duration','10'],{stdio:'ignore'});p.on('exit',c=>c?reject(new Error(`render ${c}`)):resolve());p.on('error',reject)});
    return {text:`Đã dựng xong video Blender${prompt?` về chủ đề ${prompt}`:''}.`,media:[out]};
  }});
}
