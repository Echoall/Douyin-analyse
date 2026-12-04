// 在样式加载前设定夜读 / 日读，避免闪烁（独立文件，满足 CSP script-src 'self'）
document.documentElement.classList.add('js');
try { var t = localStorage.getItem('dya-theme'); if (t === 'dark' || t === 'light') document.documentElement.dataset.theme = t; } catch (e) { /* 隐私模式 */ }
