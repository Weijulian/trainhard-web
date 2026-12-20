__d(function(g,r,i,a,m,_e,_d){"use strict";function e(e){return e&&e.__esModule?e:{default:e}}Object.defineProperty(_e,'__esModule',{value:!0}),Object.defineProperty(_e,"default",{enumerable:!0,get:function(){return B}});var n=r(_d[0]),t=r(_d[1]),s=r(_d[2]);r(_d[3]);var l=e(r(_d[4])),o=e(r(_d[5])),c=e(r(_d[6])),d=r(_d[7]),u=r(_d[8]),h=r(_d[9]),p=r(_d[10]),f=r(_d[11]),x=r(_d[12]),b=r(_d[13]),y=r(_d[14]),S=r(_d[15]),j=r(_d[16]),k=r(_d[17]);const w=['meta',...d.SYNC_TABLES];async function v(e){const n=await(0,f.getSyncConfig)(e),t=(0,f.isConfigured)(n),s=!!t&&await(0,x.isSignedIn)((0,p.appSyncDeps)(e)).catch(()=>!1);return{config:n,configured:t,signedIn:s,dirty:s?await(0,x.countDirty)(e):0}}function T(e){return e instanceof Error?e.message:String(e)}function C({config:e,onDone:n,onCancel:t}){const l=(0,u.useDb)(),[o,d]=(0,s.useState)(e.url),[h,p]=(0,s.useState)(e.anonKey),[x,b]=(0,s.useState)(!1),[y,S]=(0,s.useState)(null),w=async()=>{if(x)return;const t=(0,f.normalizeProjectUrl)(o);if(''!==e.url&&null!==t&&t!==e.url){if(!await(0,j.confirm)({title:'Projekt wechseln?',message:'Beim n\xe4chsten Anmelden werden alle Daten dieses Ger\xe4ts in das neue Projekt hochgeladen.',confirmLabel:'Wechseln'}))return}b(!0),S(null);try{await(0,f.saveConnection)(l,o,h),n()}catch(e){S({field:null===t?'url':'key',message:T(e)})}finally{b(!1)}};return(0,k.jsxs)(j.Card,{padding:"lg",style:z.cardGap,children:[(0,k.jsxs)(c.default,{style:z.stepTitle,children:[(0,k.jsx)(j.Badge,{label:"Schritt 1",tone:"primary"}),(0,k.jsx)(j.Text,{variant:"bodyStrong",children:"Projekt verbinden"})]}),(0,k.jsx)(j.Text,{variant:"caption",children:"Lege ein kostenloses Supabase-Projekt an, f\xfchre dort im SQL-Editor einmalig das Einrichtungs-Skript aus (unten unter \u201eSQL-Skript anzeigen\u201c oder \u201eSQL-Skript teilen\u201c) und trage hier die Projekt-URL und den \xf6ffentlichen Schl\xfcssel (anon key) aus den API-Einstellungen des Projekts ein."}),(0,k.jsx)(j.TextField,{label:"Projekt-URL",value:o,onChangeText:d,placeholder:"https://abcd.supabase.co",autoCapitalize:"none",autoCorrect:!1,keyboardType:"url",textContentType:"URL",returnKeyType:"next",icon:"link",error:'url'===y?.field?y.message:null}),(0,k.jsx)(j.TextField,{label:"Anon Key",value:h,onChangeText:p,placeholder:"eyJhbGciOi\u2026",autoCapitalize:"none",autoCorrect:!1,spellCheck:!1,returnKeyType:"done",onSubmitEditing:()=>{w()},icon:"lock",helper:"Nur den \xf6ffentlichen anon key verwenden, niemals den service_role key.",error:'key'===y?.field?y.message:null}),(0,k.jsxs)(c.default,{style:z.buttonRow,children:[t?(0,k.jsx)(j.Button,{title:"Abbrechen",variant:"ghost",onPress:t,disabled:x}):null,(0,k.jsx)(j.Button,{title:"Verbindung speichern",icon:"check",onPress:()=>{w()},loading:x,style:z.flex})]})]})}const L='TrainHard Cloud-Sync \u2013 SQL-Skript';async function E(){if('undefined'!=typeof navigator&&'function'!=typeof navigator.share){if(!navigator.clipboard)throw new Error('Teilen wird von diesem Browser nicht unterst\xfctzt. Markiere das Skript und kopiere es.');return await navigator.clipboard.writeText(b.SCHEMA_SQL),void(0,j.showMessage)({title:'Kopiert',message:'Das SQL-Skript ist in der Zwischenablage.'})}try{await l.default.share({message:b.SCHEMA_SQL,title:L},{dialogTitle:'SQL-Skript teilen',subject:L})}catch(e){if(e instanceof Error&&'AbortError'===e.name)return;throw e}}function A(){E().catch(e=>{(0,j.showMessage)({title:'Teilen fehlgeschlagen',message:T(e)})})}function P(){const e=(0,n.c)(12),{colors:t}=(0,j.useTheme)(),[l,o]=(0,s.useState)(!1);let d,u,h,p,f,x,y;return e[0]===Symbol.for("react.memo_cache_sentinel")?(d=(0,k.jsxs)(j.Card,{padding:"none",children:[(0,k.jsx)(j.ListRow,{icon:"note",title:"SQL-Skript anzeigen",subtitle:"Legt Tabelle und Zugriffsregeln an. Einmalig im SQL-Editor des Supabase-Projekts ausf\xfchren.",chevron:!0,onPress:()=>o(!0),accessibilityHint:"Zeigt das Einrichtungs-Skript zum Markieren und Kopieren"}),(0,k.jsx)(j.Divider,{inset:j.spacing.lg}),(0,k.jsx)(j.ListRow,{icon:"share",title:"SQL-Skript teilen",subtitle:"Z. B. an dich selbst senden und am Computer in den SQL-Editor einf\xfcgen",onPress:A,accessibilityHint:"\xd6ffnet das Teilen-Men\xfc mit dem Einrichtungs-Skript"})]}),e[0]=d):d=e[0],e[1]===Symbol.for("react.memo_cache_sentinel")?(u=()=>o(!1),e[1]=u):u=e[1],e[2]===Symbol.for("react.memo_cache_sentinel")?(h=(0,k.jsx)(j.Button,{title:"SQL-Skript teilen",icon:"share",onPress:A,fullWidth:!0}),e[2]=h):h=e[2],e[3]!==t.border||e[4]!==t.surfaceAlt?(p=[z.codeBox,{backgroundColor:t.surfaceAlt,borderColor:t.border}],e[3]=t.border,e[4]=t.surfaceAlt,e[5]=p):p=e[5],e[6]===Symbol.for("react.memo_cache_sentinel")?(f=(0,k.jsx)(j.Text,{selectable:!0,variant:"caption",color:"text",style:z.code,children:b.SCHEMA_SQL}),e[6]=f):f=e[6],e[7]!==p?(x=(0,k.jsx)(c.default,{style:p,children:f}),e[7]=p,e[8]=x):x=e[8],e[9]!==x||e[10]!==l?(y=(0,k.jsxs)(k.Fragment,{children:[d,(0,k.jsx)(j.Sheet,{visible:l,onClose:u,title:"Einrichtungs-Skript",subtitle:"In Supabase unter \u201eSQL Editor\u201c einf\xfcgen und ausf\xfchren. Erneutes Ausf\xfchren ist unsch\xe4dlich.",fullHeight:!0,footer:h,children:x})]}),e[9]=x,e[10]=l,e[11]=y):y=e[11],y}function D({initialEmail:e,onSignedIn:n}){const t=(0,u.useDb)(),[l,o]=(0,s.useState)(e),[d,h]=(0,s.useState)(''),[f,b]=(0,s.useState)(!1),[y,S]=(0,s.useState)(null),[w,v]=(0,s.useState)(null),[C,L]=(0,s.useState)(null),E=async e=>{if(!y){S(e),v(null),L(null);try{const s=(0,p.appSyncDeps)(t);if('signin'===e)await(0,x.signIn)(s,l.trim(),d),n();else{'confirmation_required'===await(0,x.signUp)(s,l.trim(),d)?L('Fast geschafft: Best\xe4tige deine E-Mail-Adresse \xfcber den Link in der Mail und melde dich dann hier an.'):n()}h('')}catch(e){v(T(e))}finally{S(null)}}};return(0,k.jsxs)(j.Card,{padding:"lg",style:z.cardGap,children:[(0,k.jsxs)(c.default,{style:z.stepTitle,children:[(0,k.jsx)(j.Badge,{label:"Schritt 2",tone:"primary"}),(0,k.jsx)(j.Text,{variant:"bodyStrong",children:"Konto"})]}),(0,k.jsx)(j.Text,{variant:"caption",children:"Registriere dich einmal mit E-Mail und Passwort. Auf weiteren Ger\xe4ten meldest du dich mit denselben Daten an."}),(0,k.jsx)(j.TextField,{label:"E-Mail",value:l,onChangeText:o,placeholder:"name@beispiel.de",autoCapitalize:"none",autoCorrect:!1,autoComplete:"email",keyboardType:"email-address",textContentType:"emailAddress",returnKeyType:"next",icon:"user"}),(0,k.jsx)(j.TextField,{label:"Passwort",value:d,onChangeText:h,placeholder:"Mindestens 6 Zeichen",secureTextEntry:!f,autoCapitalize:"none",autoCorrect:!1,autoComplete:"password",textContentType:"password",returnKeyType:"go",onSubmitEditing:()=>{E('signin')},icon:"lock",right:(0,k.jsx)(j.IconButton,{icon:f?'eye-off':'eye',accessibilityLabel:f?'Passwort verbergen':'Passwort anzeigen',onPress:()=>b(!f),size:"sm"}),error:w}),C?(0,k.jsxs)(c.default,{style:z.inline,children:[(0,k.jsx)(j.Icon,{name:"info",size:18,color:"primary"}),(0,k.jsx)(j.Text,{variant:"caption",color:"text",style:z.flex,children:C})]}):null,(0,k.jsxs)(c.default,{style:z.buttonRow,children:[(0,k.jsx)(j.Button,{title:"Registrieren",variant:"secondary",onPress:()=>{E('signup')},loading:'signup'===y,disabled:'signin'===y,style:z.flex}),(0,k.jsx)(j.Button,{title:"Anmelden",icon:"arrow-right",onPress:()=>{E('signin')},loading:'signin'===y,disabled:'signup'===y,style:z.flex})]})]})}function B(){const e=(0,u.useDb)(),{colors:n}=(0,j.useTheme)(),l=(0,h.useQuery)(e=>v(e),[],w),[o,d]=(0,s.useState)(!1),[b,L]=(0,s.useState)(!1),E=async n=>{L(!0);try{const t=await(0,x.syncNow)((0,p.appSyncDeps)(e));n||(0,j.showMessage)({title:'Synchronisiert',message:`${(0,S.formatNumber)(t.pushed,0)} hochgeladen, ${(0,S.formatNumber)(t.pulled,0)} empfangen.`})}catch(e){(0,j.showMessage)({title:'Sync fehlgeschlagen',message:T(e)})}finally{L(!1),l.reload()}},A=async()=>{if(await(0,j.confirm)({title:'Abmelden?',message:'Die Daten auf diesem Ger\xe4t bleiben erhalten. \xc4nderungen werden erst nach erneuter Anmeldung wieder synchronisiert.',confirmLabel:'Abmelden',destructive:!0}))try{await(0,x.signOut)((0,p.appSyncDeps)(e))}catch(e){(0,j.showMessage)({title:'Abmelden fehlgeschlagen',message:T(e)})}},B=(0,k.jsx)(t.Stack.Screen,{options:{title:'Cloud-Sync'}});if(l.loading&&!l.data)return(0,k.jsxs)(j.Screen,{children:[B,(0,k.jsx)(j.LoadingView,{fill:!0,label:"Sync-Status wird geladen \u2026"})]});if(!l.data)return(0,k.jsxs)(j.Screen,{children:[B,(0,k.jsx)(j.ErrorState,{fill:!0,message:l.error?.message,onRetry:l.reload})]});const{config:_,configured:M,signedIn:R,dirty:H}=l.data,Q=!M||o&&!R;return(0,k.jsxs)(j.Screen,{scroll:!0,edges:['left','right','bottom'],children:[B,(0,k.jsxs)(j.Card,{padding:"lg",style:[z.cardGap,z.topCard],children:[(0,k.jsxs)(c.default,{style:z.inline,children:[(0,k.jsx)(j.Icon,{name:"cloud",size:22,color:"primary"}),(0,k.jsx)(j.Text,{variant:"heading",style:z.flex,children:"Ger\xe4te synchronisieren"})]}),(0,k.jsx)(j.Text,{variant:"body",children:"TrainHard funktioniert komplett offline. Optional kannst du deine Daten \xfcber ein eigenes Supabase-Projekt zwischen mehreren Ger\xe4ten abgleichen."}),(0,k.jsx)(j.Text,{variant:"caption",children:"Die Daten liegen dann in deinem Projekt, nur dein Konto hat Zugriff. Fortschrittsfotos und Einstellungen werden nicht synchronisiert."})]}),Q?(0,k.jsxs)(k.Fragment,{children:[(0,k.jsx)(j.SectionHeader,{title:"Verbindung",variant:"label"}),(0,k.jsx)(C,{config:_,onDone:()=>d(!1),onCancel:M?()=>d(!1):void 0},_.url)]}):(0,k.jsxs)(k.Fragment,{children:[(0,k.jsx)(j.SectionHeader,{title:"Verbindung",variant:"label"}),(0,k.jsx)(j.Card,{padding:"none",children:(0,k.jsx)(j.ListRow,{icon:"link",title:"Projekt",subtitle:(I=_.url,I.replace(/^https?:\/\//,'')),right:R?(0,k.jsx)(j.Badge,{label:"Verbunden",tone:"success"}):void 0,chevron:!R,onPress:R?void 0:()=>d(!0),accessibilityHint:R?void 0:'Projekt-URL und Schl\xfcssel \xe4ndern'})})]}),R?null:(0,k.jsxs)(k.Fragment,{children:[(0,k.jsx)(j.SectionHeader,{title:"Einrichtung",variant:"label"}),(0,k.jsx)(P,{})]}),!M||R||Q?null:(0,k.jsxs)(k.Fragment,{children:[(0,k.jsx)(j.SectionHeader,{title:"Anmeldung",variant:"label"}),(0,k.jsx)(D,{initialEmail:_.email??'',onSignedIn:()=>{E(!0)}})]}),R?(0,k.jsxs)(k.Fragment,{children:[(0,k.jsx)(j.SectionHeader,{title:"Status",variant:"label"}),(0,k.jsxs)(j.Card,{padding:"none",children:[(0,k.jsx)(j.ListRow,{icon:"user",title:"Angemeldet als",subtitle:_.email??'Unbekannt'}),(0,k.jsx)(j.Divider,{inset:j.spacing.lg}),(0,k.jsx)(j.ListRow,{icon:"clock",title:"Letzte Synchronisierung",subtitle:_.lastSyncAt?(F=_.lastSyncAt,`${(0,y.formatRelativeDay)(F)}, ${(0,y.formatTime)(F)}`):'Noch nicht synchronisiert',right:H>0?(0,k.jsx)(j.Badge,{label:`${(0,S.formatNumber)(H,0)} offen`,tone:"warning",accessibilityLabel:`${H} \xc4nderungen noch nicht hochgeladen`}):(0,k.jsx)(j.Badge,{label:"Aktuell",tone:"success"})}),_.lastError?(0,k.jsxs)(k.Fragment,{children:[(0,k.jsx)(j.Divider,{}),(0,k.jsxs)(c.default,{style:[z.block,z.inline,{backgroundColor:n.dangerSoft}],children:[(0,k.jsx)(j.Icon,{name:"warning",size:18,color:"danger"}),(0,k.jsxs)(c.default,{style:z.flex,children:[(0,k.jsx)(j.Text,{variant:"bodyStrong",color:"danger",children:"Letzter Fehler"}),(0,k.jsx)(j.Text,{variant:"caption",color:"text",children:_.lastError})]})]})]}):null,(0,k.jsx)(j.Divider,{}),(0,k.jsx)(c.default,{style:z.block,children:(0,k.jsx)(j.Button,{title:"Jetzt synchronisieren",icon:"refresh",onPress:()=>{E(!1)},loading:b,fullWidth:!0})})]}),(0,k.jsx)(j.Card,{padding:"none",style:z.listCard,children:(0,k.jsx)(j.SwitchRow,{icon:"repeat",label:"Auto-Sync",description:"Beim App-Start, beim Zur\xfcckkehren in die App und kurz nach \xc4nderungen",value:_.autoSync,onValueChange:n=>{(0,f.setAutoSync)(e,n).catch(e=>(0,j.showMessage)({title:'Speichern fehlgeschlagen',message:T(e)}))}})}),(0,k.jsx)(j.SectionHeader,{title:"Einrichtung",variant:"label"}),(0,k.jsx)(P,{}),(0,k.jsxs)(c.default,{style:z.logout,children:[(0,k.jsx)(j.Button,{title:"Abmelden",icon:"logout",variant:"danger",onPress:()=>{A()},disabled:b,fullWidth:!0}),(0,k.jsx)(j.Text,{variant:"caption",align:"center",children:"Beim Abmelden bleiben alle Daten auf diesem Ger\xe4t erhalten."})]})]}):null,(0,k.jsx)(c.default,{style:z.bottomSpace})]});var F,I}const z=o.default.create({flex:{flex:1},inline:{flexDirection:'row',alignItems:'center',gap:j.spacing.sm},cardGap:{gap:j.spacing.md},topCard:{marginTop:j.spacing.lg},stepTitle:{flexDirection:'row',alignItems:'center',gap:j.spacing.sm},block:{padding:j.spacing.lg},buttonRow:{flexDirection:'row',gap:j.spacing.sm,alignItems:'center'},listCard:{marginTop:j.spacing.md},logout:{marginTop:j.spacing.xl,gap:j.spacing.sm},bottomSpace:{height:j.spacing.xxl},codeBox:{borderRadius:j.radius.md,borderWidth:o.default.hairlineWidth,padding:j.spacing.md,marginBottom:j.spacing.md},code:{fontFamily:'monospace',fontSize:12,lineHeight:17}})},948,[956,960,13,105,227,29,110,835,982,963,1552,1553,1554,1663,820,822,959,7]);
__d(function(g,r,i,a,m,e,d){"use strict";Object.defineProperty(e,'__esModule',{value:!0}),Object.defineProperty(e,"SCHEMA_SQL",{enumerable:!0,get:function(){return n}});const n=String.raw`-- TrainHard – optionaler Cloud-Sync über ein eigenes Supabase-Projekt.
--
-- Einrichtung: Supabase-Projekt anlegen, dieses Skript im SQL-Editor ausführen,
-- dann in der App unter Profil → Einstellungen → Cloud-Sync die Projekt-URL und den
-- anon key (Project Settings → API) eintragen und ein Konto registrieren.
--
-- Datenmodell: eine Zeile pro (Nutzer, Tabelle, Datensatz). Die Spalte data enthält die
-- rohe SQLite-Zeile als JSON. Der Server behält immer die Version mit dem neuesten
-- updated_at (Last-Writer-Wins) und vergibt bei jeder angenommenen Änderung eine
-- fortlaufende server_seq, ab der die Geräte neue Änderungen abholen.
-- Das Skript ist idempotent und kann erneut ausgeführt werden.

create table if not exists public.trainhard_records (
  user_id    uuid    not null default auth.uid() references auth.users (id) on delete cascade,
  table_name text    not null,
  id         text    not null,
  data       jsonb   not null,
  updated_at bigint  not null,
  deleted    boolean not null default false,
  server_seq bigint  not null default 0,
  primary key (user_id, table_name, id)
);

create sequence if not exists public.trainhard_records_seq;

-- Last-Writer-Wins + Änderungszähler.
-- UPDATE mit älterem updated_at wird verworfen (return null = Zeile bleibt unverändert,
-- auch bei INSERT ... ON CONFLICT DO UPDATE). Jede angenommene Änderung erhält eine neue
-- server_seq.
--
-- Reihenfolge: Die Geräte holen nur Zeilen mit server_seq > ihrem Cursor ab. nextval()
-- wird sofort vergeben, die Zeile aber erst beim COMMIT sichtbar. Ohne Sperre könnte ein
-- langsamer Push (Seqs 101–300) nach einem schnellen (Seq 301) committen; ein Gerät, das
-- dazwischen 301 abholt, würde 101–300 nie sehen. Die Transaktions-Advisory-Sperre pro
-- Nutzer (bis zum Ende der Transaktion gehalten) serialisiert die Schreibvorgänge eines
-- Kontos, sodass dessen Seqs in Commit-Reihenfolge sichtbar werden. Lesen wird nicht blockiert.
-- Bestehende Projekte: Skript erneut ausführen, damit die Funktion ersetzt wird.
create or replace function public.trainhard_records_before_write()
returns trigger
language plpgsql
set search_path = public
as $$
begin
  if tg_op = 'UPDATE' then
    if new.updated_at < old.updated_at then
      return null;
    end if;
    -- Zeilen gehören immer ihrem Besitzer.
    new.user_id := old.user_id;
  end if;
  perform pg_advisory_xact_lock(hashtext('trainhard_records'), hashtext(new.user_id::text));
  new.server_seq := nextval('public.trainhard_records_seq');
  return new;
end;
$$;

drop trigger if exists trainhard_records_before_write on public.trainhard_records;
create trigger trainhard_records_before_write
  before insert or update on public.trainhard_records
  for each row execute function public.trainhard_records_before_write();

-- Abholen neuer Änderungen: server_seq > cursor, aufsteigend.
create index if not exists trainhard_records_user_seq_idx
  on public.trainhard_records (user_id, server_seq);

-- Zeilenbasierte Zugriffsrechte: jede Person sieht und ändert nur ihre eigenen Daten.
alter table public.trainhard_records enable row level security;

drop policy if exists "trainhard_records_select_own" on public.trainhard_records;
create policy "trainhard_records_select_own" on public.trainhard_records
  for select to authenticated
  using (user_id = auth.uid());

drop policy if exists "trainhard_records_insert_own" on public.trainhard_records;
create policy "trainhard_records_insert_own" on public.trainhard_records
  for insert to authenticated
  with check (user_id = auth.uid());

drop policy if exists "trainhard_records_update_own" on public.trainhard_records;
create policy "trainhard_records_update_own" on public.trainhard_records
  for update to authenticated
  using (user_id = auth.uid())
  with check (user_id = auth.uid());

-- Gelöscht wird nie physisch (Löschungen sind Datensätze mit deleted = true),
-- daher gibt es bewusst keine DELETE-Richtlinie.

revoke all on public.trainhard_records from anon;
grant select, insert, update on public.trainhard_records to authenticated;
grant usage, select on sequence public.trainhard_records_seq to authenticated;
`},1663,[]);