import "jsr:@supabase/functions-js/edge-runtime.d.ts";
import { createClient } from "npm:@supabase/supabase-js@2";

const BOT_TOKEN = Deno.env.get("BOT_TOKEN") ?? "";
const WEBHOOK_SECRET = Deno.env.get("WEBHOOK_SECRET") ?? "";
const ADMIN_IDS = new Set((Deno.env.get("ADMIN_IDS") ?? "5900403737").split(",").map(x => Number(x.trim())).filter(Number.isFinite));
const SUPPORT_CONTACT = Deno.env.get("SUPPORT_CONTACT") ?? "@your_support";
const PREMIUM_DAYS = 30;
const PREMIUM_STARS = 100;
const DAILY_COOLDOWN = 86400;
const PREMIUM_DAILY_COOLDOWN = 21600;
const DUEL_REWARD_RATIO = 0.5;
const RARITIES = {
  common: { name: "Обычный", emoji: "⚪", weight: 60 },
  rare: { name: "Редкий", emoji: "🔵", weight: 28 },
  epic: { name: "Эпический", emoji: "🟣", weight: 9 },
  legendary: { name: "Легендарный", emoji: "🟡", weight: 3 },
} as const;
type Rarity = keyof typeof RARITIES;
type Cat = { id: number; name: string; emoji: string; rarity: Rarity; attack: number; file_id?: string | null };
const ATTACK_RANGE: Record<Rarity, [number, number]> = {
  common: [5,13], rare: [14,24], epic: [26,38], legendary: [45,62]
};
const BASE_CATS: Cat[] = [
  {id:1,name:"Мурзик",emoji:"🐱",rarity:"common",attack:9},
  {id:2,name:"Барсик",emoji:"🐈",rarity:"common",attack:11},
  {id:3,name:"Пушок",emoji:"😺",rarity:"common",attack:8},
  {id:4,name:"Снежок",emoji:"😸",rarity:"common",attack:10},
  {id:5,name:"Рыжик",emoji:"🐯",rarity:"rare",attack:18},
  {id:6,name:"Чернильница",emoji:"😼",rarity:"rare",attack:20},
  {id:7,name:"Сэр Бублик",emoji:"😹",rarity:"rare",attack:16},
  {id:8,name:"Мадам Шанель",emoji:"😻",rarity:"epic",attack:30},
  {id:9,name:"Гром",emoji:"😾",rarity:"epic",attack:34},
  {id:10,name:"Кот-Император",emoji:"🦁",rarity:"legendary",attack:52},
  {id:11,name:"Космокот",emoji:"🚀",rarity:"legendary",attack:58},
];
const MEME_RAW = "Кот-капуста|🥬|common\nКот-сосиска|🌭|common\nКот в коробке|📦|common\nКот-блинчик|🥞|common\nКот-тостер|🍞|common\nКот-пицца|🍕|common\nКот-носок|🧦|common\nКот-подушка|🛏️|common\nКот-лужа|💧|common\nЛенивый кот|😴|common\nКот-багет|🥖|common\nКот-пончик|🍩|common\nКот-капучино|☕|common\nКот-бургер|🍔|common\nКот-клубок|🧶|common\nКот-бублик|🥯|common\nКот-тапок|🩴|common\nКот-огурец|🥒|common\nКот-рулетик|🌯|common\nКот-зонт|☂️|common\nКот-арбуз|🍉|common\nКот-банан|🍌|common\nКот-лимон|🍋|common\nКот-вафля|🧇|common\nКот-мармелад|🍬|common\nКот-сыр|🧀|common\nКот-картошка|🥔|common\nКот-морковка|🥕|common\nКот-попкорн|🍿|common\nКот-блюдце|🫖|common\nКот-ковёр|🧺|common\nКот-диван|🛋️|common\nКот-будильник|⏰|common\nКот-чайник|🍵|common\nКот-кепка|🧢|common\nКот-шарф|🧣|common\nКот-варежка|🧤|common\nКот-ботинок|👢|common\nКот-зеркало|🪞|common\nКот-книга|📚|common\nКот-очки|👓|common\nКот-гитара|🎸|common\nКот-барабан|🥁|common\nКот-пингвин|🐧|common\nКот-бабочка|🦋|common\nКот-шляпа|🎩|common\nКот-шоколадка|🍫|common\nКот-леденец|🍭|common\nКот-печенька|🍪|common\nКот-гриб|🍄|common\nКот-ёжик|🦔|common\nКот-мышь|🐭|common\nКот-утка|🦆|common\nКот-лягушка|🐸|common\nКот-рыбка|🐟|common\nКот-овощ|🥦|common\nКот-мороженое|🍦|common\nКот-клюква|🍒|common\nКот-кактус|🌵|common\nКот-ромашка|🌼|common\nКот-облачко|☁️|common\nКот-снежинка|❄️|common\nКот-листик|🍃|common\nКот-жук|🐞|common\nКот-улитка|🐌|common\nКот-ёлочка|🎄|common\nКот-тыква|🎃|common\nКот-сова|🦉|common\nКот-пират|🏴|common\nКот-ковбой|🤠|common\nКот-почтальон|✉️|common\nКот-дворник|🧹|common\nКот-доктор|💉|common\nКот-часовщик|⌚|common\nКот-пожарный|🚒|common\nКот-таксист|🚕|common\nКот-поезд|🚂|common\nКот-самолётик|🛩️|common\nКот-вертолёт|🚁|common\nКот-воздушный шар|🎈|common\nНян-кот|🌈|rare\nУгрюмый кот|😾|rare\nКот с клавиатурой|⌨️|rare\nКот-бонго|🥁|rare\nДлинный кот|📏|rare\nКот-сэндвич|🥪|rare\nПушин|🩷|rare\nМару|🛁|rare\nКот-джорты|🩳|rare\nКот-наушники|🎧|rare\nКот-рок-звезда|🎤|rare\nКот-хакер|💻|rare\nКот-детектив|🕵️|rare\nКот-повар|🍳|rare\nКот-музыкант|🎷|rare\nКот-художник|🎨|rare\nКот-учёный|🔬|rare\nКот-волшебник|🪄|rare\nКот-ниндзя|🥷|rare\nКот-капитан|⚓|rare\nКот-аристократ|🎩|rare\nКот-гонщик|🏎️|rare\nКот-футболист|⚽|rare\nКот-боксёр|🥊|rare\nКот-йог|🧘|rare\nКот-стример|📺|rare\nКот-скейтер|🛹|rare\nКот-сёрфер|🏄|rare\nКот-лыжник|⛷️|rare\nКот-рыбак|🎣|rare\nКот-садовник|🌻|rare\nКот-фермер|🌾|rare\nКот-иллюзионист|🎴|rare\nКот-мим|🎭|rare\nКот-вампир|🧛|rare\nКот-призрак|👻|rare\nКот-феникс|🔥|rare\nКот-ледокол|🧊|rare\nКот-зомби|🧟|rare\nКот-самурай|🗡️|rare\nКот-дракон|🐉|epic\nКот-единорог|🦄|epic\nКот-русалка|🧜|epic\nКот-грифон|🦅|epic\nКот-сфинкс|🏺|epic\nКот-чародей|🔮|epic\nКот-маг|🧙|epic\nКот-адмирал|🚢|epic\nКот-генерал|🎖️|epic\nКот-гладиатор|🏛️|epic\nКот-викинг|🪓|epic\nКот-рыцарь|🛡️|epic\nКот-пилот|✈️|epic\nКот-дирижёр|🎼|epic\nКот-поэт|📜|epic\nКот-мыслитель|🧠|epic\nКот-гуру|🕉️|epic\nКот-шаман|🪶|epic\nКот-громовержец|⚡|epic\nКот-робот|🤖|epic\nКот-инопланетянин|👽|epic\nКот-шеф-повар|🍽️|epic\nКот-Владыка|👑|legendary\nКот-Бог Мяу|☀️|legendary\nКот-Титан|🌋|legendary\nКот-Вселенная|🌌|legendary\nКот-Тьма|🌑|legendary\nКот-Свет|✨|legendary\nКот-Время|⏳|legendary\nКот-Вечность|♾️|legendary\nЛеди Нян|🌈|rare\nМисс Пушинка|🩷|rare\nПринцесса Мяу|👸|epic\nМадам Кексик|🧁|rare\nКошка-лапка|🐾|common\nМисс Шерсть|🎀|rare\nБаронесса Мурка|🏰|epic\nКоролева Усов|👑|legendary\nТётушка Мурлыка|🌺|rare\nМисс Тапочка|👠|common\nФрекен Мяу|🍰|rare\nДива Бублик|🎤|rare\nКошка-модница|👗|rare\nМисс Зевота|🥱|common\nСеньорита Мяу|💃|rare\nЛеди Мокко|🧋|common\nМисс Клубок|🧵|common\nГерцогиня Мурка|🦢|epic\nКошка-поэтесса|✍️|rare\nМисс Сосиска|🌭|common\nГоспожа Лужа|🌧️|common\nЛеди Ленивица|🛌|common\nМадам Мармеладка|🍮|rare\nМисс Вафелька|🧇|common\nКоролева Мурлыка|💎|legendary";
const MEME_CATS: Cat[] = MEME_RAW.split("\n").filter(Boolean).map((line, i) => {
  const [name, emoji, rarityText] = line.split("|").map(x => x.trim());
  const rarity = rarityText as Rarity;
  const [lo, hi] = ATTACK_RANGE[rarity];
  return { id: 12 + i, name, emoji, rarity, attack: lo + (i * 37) % (hi - lo + 1) };
});
const RARITY_ORDER: Rarity[] = ["common","rare","epic","legendary"];
const PACKS = {
  basic: { title:"📦 Базовый пак", stars:50, count:3, min:"common" as Rarity, desc:"3 случайных котика из всех редкостей" },
  rare: { title:"💎 Редкий пак", stars:150, count:3, min:"rare" as Rarity, desc:"3 котика, минимум редкие" },
  epic: { title:"👑 Королевский пак", stars:400, count:4, min:"epic" as Rarity, desc:"4 котика, минимум эпические" },
};
const HELP_TEXT = "📜 <b>Команды CatCards</b>\n\n🎁 /daily — котик дня\n🃏 /collection — твоя коллекция\n⚔️ /duel — дуэль с котом соперника\n🛒 /shop — паки за ⭐\n⭐ /premium — подписка Premium\n👤 /profile — профиль\n🏆 /top — топ игроков\n📄 /terms — пользовательское соглашение\n❓ /help — эта справка";
const TERMS_TEXT = "📄 <b>Пользовательское соглашение CatCards</b>\nДата вступления в силу: 24.12.2026\n\n<b>1. Общие положения</b>\nИспользуя бота, ты соглашаешься с этими условиями. Если не согласен, прекрати пользоваться ботом.\n\n<b>2. Игровые предметы</b>\nКотики, карточки, монеты и статистика — виртуальные предметы внутри игры. У них нет денежной стоимости, их нельзя обменять на деньги или передать как валюту.\n\n<b>3. Платные услуги</b>\nПаки и подписка Premium оплачиваются в Telegram Stars через систему оплаты Telegram. Premium действует указанный срок и продлевается только новой покупкой. Возврат Stars регулируется правилами Telegram.\n\n<b>4. Правила поведения</b>\nЗапрещено использовать ошибки бота, автоматизировать игру, оскорблять других игроков и выдавать себя за администрацию.\n\n<b>5. Персональные данные</b>\nБот сохраняет Telegram ID, имя в профиле и игровую статистику, чтобы работала игра.\n\n<b>6. Изменения</b>\nУсловия и игровой баланс могут меняться. Актуальная версия доступна по команде /terms.\n\n<b>7. Поддержка</b>\n" + SUPPORT_CONTACT;
const CAT_HELP = "🛠 <b>Как добавить котика</b>\n\nОтправь боту <b>фото с подписью</b> (или текст без фото):\n<code>/addcat name=Мадам Пушинка | rarity=epic | attack=30 | emoji=😻</code>\n\nПоля: name (до 40 символов), rarity common/rare/epic/legendary, attack 1–100, emoji.\nУдалить: <code>/delcat ID</code> (id от 1000).";
const SUPABASE_URL = Deno.env.get("SUPABASE_URL") ?? "";
const secretKeys = JSON.parse(Deno.env.get("SUPABASE_SECRET_KEYS") ?? "{}");
const SUPABASE_SECRET = secretKeys.default;
if (!SUPABASE_URL || !SUPABASE_SECRET) console.error("Supabase server credentials are not available");
const db = createClient(SUPABASE_URL, SUPABASE_SECRET, { auth: { persistSession: false, autoRefreshToken: false } });

async function tg(method: string, body: Record<string, unknown> = {}) {
  if (!BOT_TOKEN) throw new Error("BOT_TOKEN is not configured");
  const res = await fetch("https://api.telegram.org/bot" + BOT_TOKEN + "/" + method, {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body)
  });
  const data = await res.json();
  if (!data.ok) throw new Error("Telegram " + method + ": " + (data.description ?? "unknown error"));
  return data.result;
}
async function sendMessage(chatId: number, text: string, extra: Record<string, unknown> = {}) {
  return tg("sendMessage", { chat_id: chatId, text, parse_mode: "HTML", ...extra });
}
async function sendCard(chatId: number, cat: Cat, header = "") {
  const r = RARITIES[cat.rarity];
  const stars = "★".repeat(RARITY_ORDER.indexOf(cat.rarity) + 1);
  const text = header + "<b>" + cat.emoji + " " + esc(cat.name) + "</b>\n" + r.emoji + " " + r.name + "  <code>" + stars + "</code>\n⚔️ Атака: <b>" + cat.attack + "</b>";
  if (cat.file_id) return tg("sendPhoto", { chat_id: chatId, photo: cat.file_id, caption: text, parse_mode: "HTML" });
  return sendMessage(chatId, text);
}
function esc(s: string) { return s.replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;"); }
function fmtTime(seconds: number) {
  const h = Math.floor(Math.max(seconds,0)/3600), m = Math.floor((Math.max(seconds,0)%3600)/60);
  return h ? h + " ч " + m + " мин" : m + " мин";
}
function mainMenu() {
  return { inline_keyboard: [
    [{text:"🎁 Котик дня",callback_data:"menu:daily"},{text:"🃏 Коллекция",callback_data:"menu:collection"}],
    [{text:"⚔️ Дуэль",callback_data:"menu:duel"},{text:"🛒 Магазин",callback_data:"menu:shop"}],
    [{text:"⭐ Premium",callback_data:"menu:premium"},{text:"👤 Профиль",callback_data:"menu:profile"}],
    [{text:"🏆 Топ игроков",callback_data:"menu:top"},{text:"📜 Все команды",callback_data:"menu:help"}],
    [{text:"📄 Соглашение",callback_data:"menu:terms"}]
  ]};
}
function shopKeyboard() {
  const rows = Object.entries(PACKS).map(([key,p]) => [{text:p.title+" — "+p.stars+" ⭐",callback_data:"buy:"+key}]);
  rows.push([{text:"⭐ Premium — 100 ⭐",callback_data:"buy:premium"}]);
  return {inline_keyboard:rows};
}
async function getUser(uid: number, name: string) {
  const {data: found,error} = await db.from("users").select("*").eq("user_id",uid).maybeSingle();
  if (error) throw error;
  if (!found) {
    const {data,error:insertError} = await db.from("users").insert({user_id:uid,name,coins:100}).select("*").single();
    if (insertError) throw insertError;
    return data;
  }
  if (found.name !== name) {
    const {data,error:updateError} = await db.from("users").update({name}).eq("user_id",uid).select("*").single();
    if (updateError) throw updateError;
    return data;
  }
  return found;
}
async function updateUser(uid: number, fields: Record<string,unknown>) {
  const {error} = await db.from("users").update(fields).eq("user_id",uid);
  if (error) throw error;
}
async function customCats(): Promise<Cat[]> {
  const {data,error} = await db.from("custom_cats").select("*").order("id");
  if (error) throw error;
  return (data ?? []).map((r:any) => ({id:1000+Number(r.id),name:r.name,emoji:r.emoji,rarity:r.rarity as Rarity,attack:r.attack,file_id:r.file_id}));
}
async function catalog(): Promise<Cat[]> { return [...BASE_CATS,...MEME_CATS,...await customCats()]; }
function drawCard(cats: Cat[], minRarity: Rarity = "common"): Cat {
  const allowed = RARITY_ORDER.slice(RARITY_ORDER.indexOf(minRarity));
  const weights = allowed.map(r => RARITIES[r].weight);
  const total = weights.reduce((a,b)=>a+b,0);
  let roll = Math.random()*total, rarity = allowed[0];
  for (let i=0;i<allowed.length;i++) { roll-=weights[i]; if (roll<=0) {rarity=allowed[i];break;} }
  const pool = cats.filter(c=>c.rarity===rarity);
  return pool[Math.floor(Math.random()*pool.length)];
}
async function userCards(uid:number,cats:Cat[]) {
  const {data,error} = await db.from("cards").select("cat_id").eq("user_id",uid);
  if (error) throw error;
  const byId = new Map(cats.map(c=>[c.id,c]));
  return (data??[]).map((r:any)=>byId.get(Number(r.cat_id))).filter(Boolean) as Cat[];
}
async function addCards(uid:number, catIds:number[]) {
  if (!catIds.length) return;
  const now = Math.floor(Date.now()/1000);
  const {error} = await db.from("cards").insert(catIds.map(cat_id=>({user_id:uid,cat_id,obtained_at:now})));
  if (error) throw error;
}
async function sendDaily(chatId:number,uid:number,name:string,cats:Cat[]) {
  const u = await getUser(uid,name), now = Math.floor(Date.now()/1000);
  const cooldown = Number(u.premium_until)>now ? PREMIUM_DAILY_COOLDOWN : DAILY_COOLDOWN;
  const left = Number(u.last_daily)+cooldown-now;
  if (left>0) return sendMessage(chatId,"⏳ Следующий котик будет через <b>"+fmtTime(left)+"</b>.");
  const cat = drawCard(cats);
  await addCards(uid,[cat.id]);
  await updateUser(uid,{last_daily:now});
  return sendCard(chatId,cat,"🎁 <b>Твой котик!</b>\n\n");
}
async function sendCollection(chatId:number,uid:number,cats:Cat[]) {
  const cards = await userCards(uid,cats);
  if (!cards.length) return sendMessage(chatId,"🃏 Коллекция пуста. Забери первого котика: /daily");
  const lines = cards.slice(0,20).map(c=>c.emoji+" "+esc(c.name)+" — "+RARITIES[c.rarity].emoji+" ⚔️"+c.attack);
  let text = "🃏 <b>Коллекция</b>\nКарт: "+cards.length+" · Общая сила: "+cards.reduce((s,c)=>s+c.attack,0)+"\n\n"+lines.join("\n");
  if (cards.length>20) text += "\n\n…и ещё "+(cards.length-20);
  return sendMessage(chatId,text);
}
async function sendProfile(chatId:number,uid:number,name:string,cats:Cat[]) {
  const u=await getUser(uid,name), cards=await userCards(uid,cats);
  const premium=Number(u.premium_until)>Math.floor(Date.now()/1000) ? "⭐ до "+new Date(Number(u.premium_until)*1000).toLocaleDateString("ru-RU",{timeZone:"Europe/Moscow"}) : "нет";
  return sendMessage(chatId,"👤 <b>"+esc(name)+"</b>\n\n💰 Монеты: <b>"+u.coins+"</b>\n🃏 Карт: <b>"+cards.length+"</b> · ⚔️ Сила: <b>"+cards.reduce((s,c)=>s+c.attack,0)+"</b>\n🏆 Побед в дуэлях: <b>"+u.wins+"</b>\n⭐ Premium: "+premium);
}
async function sendDuel(chatId:number,uid:number,name:string,cats:Cat[]) {
  const mine=await userCards(uid,cats);
  if (!mine.length) return sendMessage(chatId,"⚔️ Для дуэли нужен котик. Получи его через /daily");
  const u=await getUser(uid,name), me=mine[Math.floor(Math.random()*mine.length)], enemy=drawCard(cats);
  const myScore=me.attack*(0.8+Math.random()*0.4), enemyScore=enemy.attack*(0.8+Math.random()*0.4);
  let result="💥 <b>Поражение.</b> Попробуй ещё раз!";
  if (myScore>=enemyScore) {
    const reward=Math.max(1,Math.floor(enemy.attack*DUEL_REWARD_RATIO));
    await updateUser(uid,{coins:Number(u.coins)+reward,wins:Number(u.wins)+1});
    result="🏆 <b>Победа!</b> +"+reward+" 💰";
  }
  return sendMessage(chatId,"⚔️ <b>Дуэль</b>\n\nТы: "+me.emoji+" "+esc(me.name)+" ("+me.attack+")\nСоперник: "+enemy.emoji+" "+esc(enemy.name)+" ("+enemy.attack+")\n\n"+result);
}
async function sendShop(chatId:number) {
  const lines=["🛒 <b>Магазин паков</b>","Оплата в Telegram Stars ⭐\n"];
  for (const p of Object.values(PACKS)) lines.push(p.title+" — <b>"+p.stars+" ⭐</b>\n<i>"+p.desc+"</i>");
  return sendMessage(chatId,lines.join("\n\n"),{reply_markup:shopKeyboard()});
}
async function sendPremium(chatId:number) {
  return sendMessage(chatId,"⭐ <b>CatCards Premium</b>\n\n• Котик через каждые 6 ч вместо 24 ч\n• Срок: 30 дней\n• Стоимость: <b>100 ⭐</b>",{reply_markup:{inline_keyboard:[[{text:"Купить за 100 ⭐",callback_data:"buy:premium"}]]}});
}
async function sendTop(chatId:number) {
  const {data,error}=await db.from("users").select("name,wins,coins").order("wins",{ascending:false}).order("coins",{ascending:false}).limit(10);
  if(error) throw error;
  if(!data?.length) return sendMessage(chatId,"🏆 Пока нет игроков.");
  const medals=["🥇","🥈","🥉"];
  return sendMessage(chatId,"🏆 <b>Топ игроков</b>\n\n"+data.map((p:any,i:number)=>(medals[i]??(i+1)+".")+" "+esc(p.name??"Игрок")+" — "+p.wins+" побед").join("\n"));
}
async function handleBuy(chatId:number,cbId:string,key:string) {
  let title="",desc="",stars=0,payload="";
  if(key==="premium"){title="⭐ CatCards Premium";desc="Premium на 30 дней: котик каждые 6 ч";stars=PREMIUM_STARS;payload="premium";}
  else if(key in PACKS){const p=PACKS[key as keyof typeof PACKS];title=p.title;desc=p.desc;stars=p.stars;payload="pack:"+key;}
  else {await tg("answerCallbackQuery",{callback_query_id:cbId,text:"Такого товара нет",show_alert:true});return;}
  await tg("answerCallbackQuery",{callback_query_id:cbId});
  return tg("sendInvoice",{chat_id:chatId,title,description:desc,payload,currency:"XTR",prices:[{label:title,amount:stars}],provider_token:""});
}
function parseFields(args:string) {
  const out:Record<string,string>={};
  for(const part of (args??"").split(/[|\n]/)){const i=part.indexOf("=");if(i>=0)out[part.slice(0,i).trim().toLowerCase()]=part.slice(i+1).trim();}
  return out;
}
async function handleMessage(m:any) {
  if(!m.from || !m.chat) return;
  const uid=Number(m.from.id), name=m.from.first_name ? [m.from.first_name,m.from.last_name].filter(Boolean).join(" ") : "Игрок";
  const raw=String(m.text??m.caption??"").trim();
  const match=raw.match(/^\/(\w+)(?:@\w+)?(?:\s+([\s\S]*))?$/);
  if(!match) return;
  const command=match[1].toLowerCase(), args=match[2]??"", chatId=Number(m.chat.id);
  const cats=await catalog();
  if(command==="start"){
    if(args==="daily") return sendDaily(chatId,uid,name,cats);
    const u=await getUser(uid,name);
    return sendMessage(chatId,"🐾 <b>Добро пожаловать в CatCards!</b>\n\nСобирай котиков, сражайся в дуэлях и открывай паки.\n💰 Стартовый баланс: <b>"+u.coins+"</b> монет.\n\n"+HELP_TEXT+"\n\n📄 Продолжая игру, ты принимаешь соглашение: /terms\nВыбери действие кнопкой ниже 👇",{reply_markup:mainMenu()});
  }
  if(command==="help") return sendMessage(chatId,HELP_TEXT);
  if(command==="terms") return sendMessage(chatId,TERMS_TEXT);
  if(command==="daily"){
    if(m.chat.type!=="private"){
      const me=await tg("getMe");
      return sendMessage(chatId,"🎁 <b>Котик дня</b> забирается в личке с ботом.",{reply_markup:{inline_keyboard:[[{text:"🎁 Получить бонус",url:"https://t.me/"+me.username+"?start=daily"}]]}});
    }
    return sendDaily(chatId,uid,name,cats);
  }
  if(command==="collection") return sendCollection(chatId,uid,cats);
  if(command==="duel") return sendDuel(chatId,uid,name,cats);
  if(command==="shop") return sendShop(chatId);
  if(command==="premium") return sendPremium(chatId);
  if(command==="profile") return sendProfile(chatId,uid,name,cats);
  if(command==="top") return sendTop(chatId);
  if(command==="cathelp"){
    if(ADMIN_IDS.has(uid)) return sendMessage(chatId,CAT_HELP);
    return;
  }
  if(command==="addcat"){
    if(!ADMIN_IDS.has(uid)) return;
    const f=parseFields(args), catName=f.name??"";
    if(!catName||catName.length>40) return sendMessage(chatId,"❌ Нужно поле <code>name</code> (до 40 символов). Подробно: /cathelp");
    const rarity=(f.rarity??"common").toLowerCase() as Rarity;
    if(!(rarity in RARITIES)) return sendMessage(chatId,"❌ <code>rarity</code>: common / rare / epic / legendary");
    const [lo,hi]=ATTACK_RANGE[rarity]; const attack=f.attack===undefined?lo+Math.floor(Math.random()*(hi-lo+1)):Number(f.attack);
    if(!Number.isInteger(attack)||attack<1||attack>100) return sendMessage(chatId,"❌ <code>attack</code> должен быть целым числом от 1 до 100");
    const emoji=f.emoji??"🐱", fileId=m.photo?.length?m.photo[m.photo.length-1].file_id:null;
    const {data,error}=await db.from("custom_cats").insert({name:catName,emoji,rarity,attack,file_id:fileId,created_at:Math.floor(Date.now()/1000)}).select("id").single();
    if(error) throw error;
    const catId=1000+Number(data.id);
    return sendCard(chatId,{id:catId,name:catName,emoji,rarity,attack,file_id:fileId},"✅ <b>Котик добавлен</b> (id "+catId+")\n\n");
  }
  if(command==="delcat"){
    if(!ADMIN_IDS.has(uid)) return;
    const catId=Number(args.trim());
    if(!Number.isInteger(catId)||catId<1000) return sendMessage(chatId,"Использование: <code>/delcat ID</code>. Удалять можно только id от 1000.");
    const {data,error}=await db.from("custom_cats").delete().eq("id",catId-1000).select("id");
    if(error) throw error;
    return sendMessage(chatId,data?.length?"🗑 Котик удалён.":"Котик с таким id не найден.");
  }
}
async function handleCallback(q:any) {
  const uid=Number(q.from.id), name=q.from.first_name?[q.from.first_name,q.from.last_name].filter(Boolean).join(" "):"Игрок";
  const chatId=Number(q.message?.chat?.id), action=String(q.data??"");
  if(!chatId) return;
  const cats=await catalog();
  if(action.startsWith("menu:")){
    await tg("answerCallbackQuery",{callback_query_id:q.id});
    const key=action.slice(5);
    if(key==="daily") return sendDaily(chatId,uid,name,cats);
    if(key==="collection") return sendCollection(chatId,uid,cats);
    if(key==="duel") return sendDuel(chatId,uid,name,cats);
    if(key==="shop") return sendShop(chatId);
    if(key==="premium") return sendPremium(chatId);
    if(key==="profile") return sendProfile(chatId,uid,name,cats);
    if(key==="top") return sendTop(chatId);
    if(key==="help") return sendMessage(chatId,HELP_TEXT);
    if(key==="terms") return sendMessage(chatId,TERMS_TEXT);
  }
  if(action.startsWith("buy:")) return handleBuy(chatId,q.id,action.slice(4));
  await tg("answerCallbackQuery",{callback_query_id:q.id});
}
async function handleUpdate(u:any) {
  if(u.message?.successful_payment) {
    const m=u.message, payment=m.successful_payment, uid=Number(m.from.id);
    const name=m.from.first_name?[m.from.first_name,m.from.last_name].filter(Boolean).join(" "):"Игрок";
    const payload=String(payment.invoice_payload??"");
    console.log("Payment success",uid,payload,payment.telegram_payment_charge_id);
    if(payload==="premium"){
      const user=await getUser(uid,name), now=Math.floor(Date.now()/1000), base=Math.max(Number(user.premium_until),now);
      await updateUser(uid,{premium_until:base+PREMIUM_DAYS*86400});
      return sendMessage(Number(m.chat.id),"⭐ <b>Premium активирован</b> на 30 дней! Спасибо за поддержку 🐾");
    }
    if(payload.startsWith("pack:")){
      const p=PACKS[payload.slice(5) as keyof typeof PACKS];
      if(!p) return;
      const cats=await catalog(), chosen=Array.from({length:p.count},()=>drawCard(cats,p.min));
      await addCards(uid,chosen.map(c=>c.id));
      await sendMessage(Number(m.chat.id),"🎉 <b>Пак открыт!</b>");
      for(const c of chosen) await sendCard(Number(m.chat.id),c);
    }
    return;
  }
  if(u.message) return handleMessage(u.message);
  if(u.callback_query) return handleCallback(u.callback_query);
  if(u.pre_checkout_query) return tg("answerPreCheckoutQuery",{pre_checkout_query_id:u.pre_checkout_query.id,ok:true});
}
Deno.serve(async (req:Request) => {
  const url = new URL(req.url);
  if(req.method==="GET" && url.searchParams.get("setup")==="1") {
    const html = `<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>CatCards setup</title><body style="font:16px system-ui;max-width:560px;margin:40px auto;padding:0 16px;background:#111;color:#eee"><h2>🐾 CatCards — подключение Telegram</h2><p>Сначала добавь в Supabase Secrets переменные <b>BOT_TOKEN</b> и <b>WEBHOOK_SECRET</b>. Затем введи здесь то же значение WEBHOOK_SECRET.</p><input id="s" type="password" placeholder="WEBHOOK_SECRET" style="box-sizing:border-box;width:100%;padding:14px;margin:10px 0;background:#222;color:white;border:1px solid #555;border-radius:8px"><button id="b" style="padding:12px 18px;border:0;border-radius:8px">Зарегистрировать webhook</button><pre id="o" style="white-space:pre-wrap"></pre><script>document.getElementById('b').onclick=async()=>{const out=document.getElementById('o');out.textContent='Подключаю…';try{const r=await fetch(location.pathname+'?register=1',{method:'POST',headers:{'x-setup-secret':document.getElementById('s').value}});const t=await r.text();out.textContent=t;if(r.ok)out.textContent='Готово! Webhook зарегистрирован. Открой Telegram и отправь боту /start.';}catch(e){out.textContent=String(e)}};</script></body></html>`;
    return new Response(html,{headers:{"content-type":"text/html; charset=utf-8"}});
  }
  if(req.method==="GET") return new Response(JSON.stringify({ok:true,service:"catcards-webhook",configured:!!BOT_TOKEN&&!!WEBHOOK_SECRET}),{headers:{"content-type":"application/json"}});
  if(req.method!=="POST") return new Response("Method Not Allowed",{status:405});
  if(url.searchParams.get("register")==="1") {
    if(!BOT_TOKEN||!WEBHOOK_SECRET||!SUPABASE_SECRET) return new Response("Сначала добавь BOT_TOKEN и WEBHOOK_SECRET в Supabase Secrets",{status:503});
    if(req.headers.get("x-setup-secret")!==WEBHOOK_SECRET) return new Response("Неверный WEBHOOK_SECRET",{status:403});
    try {
      const endpoint=url.origin+url.pathname;
      await tg("setWebhook",{url:endpoint,secret_token:WEBHOOK_SECRET,allowed_updates:["message","callback_query","pre_checkout_query"],drop_pending_updates:false});
      await tg("setMyCommands",{commands:[
        {command:"start",description:"Начать игру"},{command:"daily",description:"Котик дня"},
        {command:"collection",description:"Моя коллекция"},{command:"duel",description:"Дуэль с соперником"},
        {command:"shop",description:"Магазин паков"},{command:"premium",description:"Подписка Premium"},
        {command:"profile",description:"Профиль"},{command:"top",description:"Топ игроков"},
        {command:"terms",description:"Пользовательское соглашение"},{command:"help",description:"Справка по командам"}
      ]});
      await tg("setMyShortDescription",{short_description:"🐾 Карточные котики, дуэли и паки за ⭐ Telegram Stars"});
      await tg("setMyDescription",{description:"🐾 CatCards — коллекционная игра с котиками!\n\n🎁 /daily — бесплатный котик каждые 24 часа\n⚔️ /duel — дуэли с котами соперников\n🛒 /shop — паки с редкими котиками за Telegram Stars\n⭐ /premium — меньше кулдаун и бонусы\n\nНажми /start, чтобы начать!"});
      return new Response(JSON.stringify({ok:true,webhook:endpoint}),{headers:{"content-type":"application/json"}});
    } catch(e) { console.error("Webhook registration failed",e); return new Response("Не удалось зарегистрировать webhook",{status:502}); }
  }
  if(!BOT_TOKEN||!WEBHOOK_SECRET||!SUPABASE_SECRET) return new Response("Bot secrets are not configured",{status:503});
  if(req.headers.get("x-telegram-bot-api-secret-token")!==WEBHOOK_SECRET) return new Response("Forbidden",{status:403});
  try {
    const update=await req.json();
    await handleUpdate(update);
    return new Response("OK",{status:200});
  } catch(e) {
    console.error("CatCards webhook error",e);
    return new Response("Internal error",{status:500});
  }
});
