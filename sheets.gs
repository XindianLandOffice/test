// Google Apps Script: bind to a spreadsheet or configure its ID in Script Properties.
// Set SHEET_ID and SHEETS_SECRET in Project Settings > Script Properties.
function doPost(e) {
  const reply = x => ContentService.createTextOutput(JSON.stringify(x)).setMimeType(ContentService.MimeType.JSON);
  let lock;
  try {
    const props = PropertiesService.getScriptProperties();
    const body = JSON.parse(e.postData.contents);
    const secret = props.getProperty('SHEETS_SECRET');
    if (!secret || body.secret !== secret) return reply({ok:false});
    const r = body.record;
    if (!r || !r.room || !r.result) return reply({ok:false});
    lock = LockService.getScriptLock(); lock.waitLock(15000);
    const ss = SpreadsheetApp.openById(props.getProperty('SHEET_ID'));
    let sh = ss.getSheetByName('救援成績') || ss.insertSheet('救援成績');
    if (!sh.getLastRow()) sh.appendRow(['房間 ID','組別','分隊','儲存時間','難度','目標秒數','各輪秒數','原始分數','完成份數','總份數','回收分','結局達成','時間鎖星等（組別）','倉庫星等（組別）','結局分（組別）','總分（組別）','完整 JSON']);
    if(sh.getLastRow()>1 && sh.getRange(2,1,sh.getLastRow()-1,1).createTextFinder(r.room).matchEntireCell(true).findNext())return reply({ok:true,duplicate:true});
    const x=r.result,g=r.groupGrade||{};
    sh.appendRow([r.room,r.group,r.team,r.savedAt,x.difficulty||'',x.target,JSON.stringify(x.lock||[]),x.raw,x.rescued,x.total,x.junk,x.endingReached,g.lockStars??'',g.warehouseStars??'',g.endingPoints??'',g.total??'',JSON.stringify(r)]);
    SpreadsheetApp.flush();return reply({ok:true});
  } catch(err){return reply({ok:false});} finally {if(lock)lock.releaseLock();}
}
