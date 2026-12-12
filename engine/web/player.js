  resize();
  try {
    const [{default: createPlayer},files]=await Promise.all([import('./game.js'),readBundle()]);
    await createPlayer({canvas,files,bindPlayer:listen,fail,onAbort:fail});
  } catch (error) {
    fail('载入游戏失败，请通过 HTTP 打开完整游戏目录。\n'+error);
  }
