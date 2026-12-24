import {test,expect} from '@playwright/test';
import sharp from 'sharp';
const base=process.env.QUIZ_URL||'http://localhost:3000';
test('independent rounds, immediate scores and incomplete indicators across six browsers',async({browser})=>{
 const contexts=[];const errors=[];
 const make=async(mobile=false)=>{const ctx=await browser.newContext({viewport:mobile?{width:390,height:844}:{width:1440,height:1000},isMobile:mobile,hasTouch:mobile});contexts.push(ctx);const p=await ctx.newPage();p.on('pageerror',e=>errors.push(e.message));return p;};
 const host=await make();await host.goto(base);await expect(host.getByRole('heading',{name:'Christmas Quiz',exact:true})).toBeVisible();await host.waitForTimeout(1000);await host.screenshot({path:'../../work/updated-landing.png',fullPage:true});
 await host.getByRole('button',{name:'Host a game'}).click();await expect(host.getByRole('heading',{name:'Lobby',exact:true})).toBeVisible();const code=new URL(host.url()).searchParams.get('room');const url=base+'/api/rooms/'+code;
 const photo=await sharp({create:{width:60,height:60,channels:3,background:'#c6dbbd'}}).jpeg().toBuffer();const players=[];
 for(let i=0;i<6;i++){const page=await make(true);players.push(page);await page.goto(base+'/?room='+code);await page.getByLabel('Your name',{exact:true}).fill('Player '+(i+1));await page.locator('input[type=file]').first().setInputFiles({name:'test.jpg',mimeType:'image/jpeg',buffer:photo});await page.getByRole('button',{name:'Join game',exact:true}).click();await expect(page.getByText('Waiting for the host to start.')).toBeVisible();}
 await expect(host.getByText('6 / 20')).toBeVisible();await host.getByRole('button',{name:'Start quiz'}).click();await expect(players[0].getByRole('heading',{name:'Baby names',exact:true})).toBeVisible({timeout:20000});
 await players[0].getByLabel('Your answer',{exact:true}).fill('Mohammed');await players[0].getByRole('button',{name:'Question 20',exact:true}).click();await players[0].getByRole('button',{name:'Submit round',exact:true}).click();await players[0].getByRole('dialog').getByRole('button',{name:'Submit round',exact:true}).click();
 await expect(players[0].getByRole('heading',{name:'Oxford Word of the Year',exact:true})).toBeVisible({timeout:20000});await expect(players[1].getByRole('heading',{name:'Baby names',exact:true})).toBeVisible();
 const row=host.locator('.race-row').filter({hasText:'Player 1'});await expect(row.locator('.score')).toHaveText('1');await expect(row.locator('.incomplete-star')).toHaveText('*');await expect(row.locator('.round-points')).toHaveText('1/5');await expect(host.getByText('* Not all rounds completed.',{exact:false})).toBeVisible();
 await players[0].getByLabel('Your answer',{exact:true}).fill('Post truth');await players[0].waitForTimeout(900);await players[0].reload();await expect(players[0].getByLabel('Your answer',{exact:true})).toHaveValue('Post truth');await expect(players[0].getByRole('heading',{name:'Oxford Word of the Year',exact:true})).toBeVisible();expect(await players[0].evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy();await players[0].waitForTimeout(500);await players[0].screenshot({path:'../../work/updated-mobile.png',fullPage:true});
 const key=await(await host.request.get(url+'/bank')).json();const state=await(await players[0].request.get(url)).json();const answers=r=>Object.fromEntries(key.rounds[r].questions.map(q=>[q.id,{text:q.answer,...(q.years?{years:q.years.map(String)}:{})}]));
 const submit=async(page,round)=>{const r=await page.request.post(url+'/submit',{data:{epoch:state.epoch,round,answers:answers(round)}});expect(r.ok()).toBeTruthy();};
 for(let r=1;r<5;r++)await submit(players[0],r);
 await expect(players[0].getByRole('heading',{name:'Quiz complete',exact:true})).toBeVisible({timeout:20000});await expect(row.locator('.incomplete-star')).toHaveCount(0);await expect(row.locator('.round-points')).toHaveText('5/5');await expect(host.locator('.incomplete-star')).toHaveCount(5);await expect(players[1].getByRole('heading',{name:'Baby names',exact:true})).toBeVisible();
 expect((await(await players[0].request.get(url)).json()).reveal).toEqual([]);
 await host.getByRole('button',{name:'TV view'}).click();await host.waitForTimeout(700);const tv=contexts[0].pages().at(-1);await tv.waitForLoadState();await expect(tv.locator('.incomplete-star')).toHaveCount(5);await tv.screenshot({path:'../../work/updated-leaderboard.png',fullPage:true});
 for(let r=0;r<5;r++)await Promise.all(players.slice(1).map(p=>submit(p,r)));
 await expect(host.locator('.incomplete-star')).toHaveCount(0);await expect(host.getByRole('button',{name:'Confirm final results'})).toBeEnabled({timeout:20000});await host.getByRole('button',{name:'Confirm final results'}).click();await expect(host.getByRole('heading',{name:'Results',exact:true})).toBeVisible();
 await host.getByRole('button',{name:'Delete game',exact:true}).click();await host.getByRole('dialog').getByRole('button',{name:'Delete game',exact:true}).click();await expect(host.getByRole('heading',{name:'Christmas Quiz',exact:true})).toBeVisible();expect(errors).toEqual([]);
 for(const ctx of contexts)await ctx.close();
});
