// Only a saved or delivered recipe identifies a game genre and its artwork.
export function showPoster(recipe=null, title='', sprite=null) {
  const poster=document.querySelector('.poster');
  const image=poster.querySelector('#art');
  const genre=recipe?.game;
  const cover=genre==='rally' || genre==='patrol';
  poster.dataset.view=cover?'cover':'studio';
  poster.querySelector('.poster-sprite')?.remove();
  const src=cover?'/'+genre+'.webp':'/arcade-star.webp';
  if(image.getAttribute('src')!==src)image.src=src;
  image.alt=cover?(genre==='rally'?'A fox racing a kart':'A patrol ship above a planet'):'';
  image.hidden=Boolean(!cover && sprite);
  if(image.hidden){
    sprite.className='poster-sprite';
    sprite.setAttribute('aria-hidden','true');
    image.after(sprite);
  }
  poster.querySelector('#poster-title').textContent=title || recipe?.title || 'Weekend Arcade';
}
