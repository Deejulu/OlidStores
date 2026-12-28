(function(){
  if(window.__srInit) return; window.__srInit=true;
  function enabled(){ try { return window.__srEnabled !== false; } catch(e){ return true; } }
  function init(){
    if(!enabled()) return;
    if(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches){
      document.querySelectorAll('[data-reveal]').forEach(function(el){ el.classList.add('sr-in'); });
      return;
    }
    var els = document.querySelectorAll('[data-reveal]');
    if(!els.length) return;
    els.forEach(function(el){
      var t = el.getAttribute('data-reveal') || 'fade-up';
      el.classList.add('sr');
      if(t==='slide-left') el.classList.add('sr-slide-left');
      else if(t==='slide-right') el.classList.add('sr-slide-right');
      else if(t==='pop') el.classList.add('sr-pop');
      else if(t==='fade') el.classList.add('sr-fade');
      if(el.tagName==='IMG') el.classList.add('sr-img');
      var d = el.getAttribute('data-reveal-delay');
      if(d) el.style.transitionDelay = d + 'ms';
    });
    var io = new IntersectionObserver(function(entries){
      entries.forEach(function(e){
        if(e.isIntersecting){
          var el = e.target;
          el.classList.add('sr-in');
          el.style.willChange = 'auto';
          io.unobserve(el);
        }
      });
    }, {threshold:0.12, rootMargin:'0px 0px -40px 0px'});
    els.forEach(function(el){ io.observe(el); });
    var groups = {};
    els.forEach(function(el){
      var g = el.getAttribute('data-reveal-group') || el.parentElement;
      if(!groups[g]) groups[g]=[];
      groups[g].push(el);
    });
    Object.keys(groups).forEach(function(g){
      var arr = groups[g];
      if(arr.length > 1){
        arr.forEach(function(el,i){
          var base = parseInt(el.getAttribute('data-reveal-delay')||'0',10);
          var delay = Math.min(base + i*60, 400);
          el.style.transitionDelay = delay + 'ms';
        });
      }
    });
    window.addEventListener('pageshow', function(ev){
      if(ev.persisted){
        document.querySelectorAll('[data-reveal]').forEach(function(el){ el.classList.add('sr-in'); });
      }
    });
  }
  if(document.readyState === 'loading'){
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
