//切換側邊欄的顯示和隱藏
function toggleSidebar(){
  document.getElementById('sidebar').toggleAttribute('hidden');
}

//設定狀態欄的文字
function setHint(text){
  document.getElementById('status').textContent = text;
}

function toggleMenu(menu){
   const wasOpen = menu.classList.contains('open');
   closeMenus();
   if(!wasOpen) menu.classList.add('open')

}

//關閉所有目前打開的menu
function closeMenus(){
  document.querySelectorAll('.menu.open').forEach(m => m.classList.remove('open'));
}


//主要UI控制程序
function bindUI() {
  document.getElementById('btn-layers').addEventListener('click', toggleSidebar);

  // 下拉選單：點按鈕開關，點到別處就關閉
  document.querySelectorAll('.menu-btn').forEach(btn => {
    const menu = btn.parentElement;
    if (!menu.querySelector('.dropdown')) return;      // 如果沒有下拉選單就直接跳過
    btn.addEventListener('click', () => toggleMenu(menu));
  });


  // 選項：事件委派，統一用 data-action 分派
  document.getElementById('toolbar').addEventListener('click', e => {
    const action = e.target.dataset.action;
    if (!action) return;
    closeMenus();
    startAction(action);
  });
}

function startAction(action) {
  const info = {
    add: '點選地圖創建圖徵',
    delete: '點選圖徵並按鍵盤delete刪除',
    distance: '點選兩個點圖徵以計算其直線距離',
    length:'點選一個線段圖徵以計算其長度',
    area: '點選一個面圖徵以計算其面積',
  };
  const func = {
    add: drawFeature,
    delete: deleteFeature,
    distance:measureDistance,
    length: measureLength,
    area: measureArea,
  }
  setHint(info[action]);
  func[action]();
}

$(bindUI);