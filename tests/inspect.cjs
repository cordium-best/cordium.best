// Runs in the page: finds sideways scroll, small targets and text that is cut off.
module.exports = function inspect() {
  const found = [];
  const root = document.documentElement;
  if (root.scrollWidth > innerWidth) found.push(`sideways scroll ${root.scrollWidth} > ${innerWidth}`);
  const scope = document.querySelector('dialog[open]') || document;
  for (const element of scope.querySelectorAll('a,button,input,select,textarea,summary,h1,h2,h3,p,small,b,dd,dt,label')) {
    if (element.closest('[inert]') || !element.checkVisibility({ visibilityProperty: true }) || element.closest('.skip-link, .sr')) continue;
    const box = element.getBoundingClientRect();
    if (!box.width || !box.height) continue;
    const name = `${element.tagName.toLowerCase()}#${element.id || element.className} "${(element.textContent || '').trim().slice(0, 30)}"`;
    if (box.left < -1 || box.right > innerWidth + 1) found.push(`off screen: ${name}`);
    const style = getComputedStyle(element);
    if (element.scrollWidth > element.clientWidth + 1 && style.display !== 'inline' && style.overflowX !== 'auto' && style.textOverflow !== 'ellipsis' && element.tagName !== 'INPUT' && element.tagName !== 'TEXTAREA') found.push(`cut off: ${name}`);
    const target = element.matches('a,button,select,summary,textarea,input:not([type=checkbox])');
    const inText = element.matches('p a, li a:not(.rows a)') && style.display === 'inline';
    if (target && !inText && (box.height < 43.5 || box.width < 43.5)) found.push(`small target ${Math.round(box.width)}x${Math.round(box.height)}: ${name}`);
  }
  return found;
};
