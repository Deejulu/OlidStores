(function(){
  var slider=document.querySelector('.showcase-slider');
  if(!slider) return;
  var track=slider.querySelector('.showcase-track');
  var slides=slider.querySelectorAll('.showcase-slide');
  if(slides.length<=1){
    slider.querySelectorAll('.showcase-btn,.showcase-dots').forEach(function(e){e.style.display='none'});
    return;
  }
  var idx=0, timer=null, paused=false;
  var reduced=window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  function go(n){idx=(n+slides.length)%slides.length;track.style.transform='translateX(-'+(idx*100)+'%)';}
  function play(){if(reduced||paused) return; timer=setInterval(function(){go(idx+1);},6000);}
  function stop(){if(timer){clearInterval(timer);timer=null;}}
  slider.querySelector('.showcase-btn.next').addEventListener('click',function(){stop();go(idx+1);play();});
  slider.querySelectorAll('.showcase-thumb,.showcase-dot').forEach(function(b){b.addEventListener('click',function(){stop();go(parseInt(b.dataset.index,10));play();});});
  slider.querySelector('.showcase-btn.prev').addEventListener('click',function(){stop();go(idx-1);play();});
  slider.addEventListener('mouseenter',function(){paused=true;stop();});
  slider.addEventListener('mouseleave',function(){paused=false;play();});
  document.addEventListener('visibilitychange',function(){if(document.hidden){stop();}else{play();}});
  play();
})();
