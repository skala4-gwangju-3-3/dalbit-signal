// 새 배포 직후 옛 화면이 사라진 덩어리(/_next/static/chunks/…)를 못 받으면 화면이 빈 채로 멈춘다.
// 이때 한 번 새로고침해 새 화면을 받게 하는 인라인 스크립트(layout.tsx가 hydration 전에 싣는다).
// 무한 새로고침만 막으면 되므로 '탭당 1번'이 아니라 '마지막 시도 뒤 60초'로 막는다.
// 오래 열어 둔 탭에서 배포가 두 번 이상 있어도 다시 복구된다. 값은 시각(ms)이고, 옛 값 "1"은 아주 오래된 시각으로 본다.
export const chunkRecoverScript = `
(() => {
  function recover() {
    if (!navigator.onLine) return;
    try {
      const key = 'dalbit.chunk-reload';
      const last = Number(sessionStorage.getItem(key)) || 0;
      if (Date.now() - last < 60000) return;
      sessionStorage.setItem(key, String(Date.now()));
      location.reload();
    } catch { /* Never loop if storage is unavailable. */ }
  }
  addEventListener('error', e => {
    const node = e.target;
    if (node instanceof HTMLScriptElement && node.src.startsWith(location.origin + '/_next/static/chunks/')) recover();
    else if (e.error?.name === 'ChunkLoadError') recover();
  }, true);
  addEventListener('unhandledrejection', e => {
    if (e.reason?.name === 'ChunkLoadError' || String(e.reason?.message).includes('Failed to load chunk /_next/static/')) recover();
  });
})();
`;
