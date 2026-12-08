/* ==========================================================================
   Olid Stores — Homepage Hero Image Slider
   --------------------------------------------------------------------------
   Auto-rotating, touch-friendly image slider for the homepage hero section.
   Auto-rotates every 4s; pauses on hover/touch; resyncs on resize.
   ========================================================================== */
(function () {
    var slider = document.querySelector('.hero-slider');
    if (!slider) return;

    var track = slider.querySelector('.hero-slider-track');
    var cards = slider.querySelectorAll('.hero-slider-card');
    var prevBtn = slider.querySelector('.hero-slider-arrow-prev');
    var nextBtn = slider.querySelector('.hero-slider-arrow-next');
    var dots = slider.querySelectorAll('.hero-slider-dot');

    var cardCount = cards.length;
    if (cardCount <= 1 || !track) return;

    var SLIDE_MS = 600; // must match the track transition in pages.css
    var autoRotateInterval = 4000; // 4 seconds
    var autoRotateTimer = null;
    var resizeTimer = null;

    var reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduceMotion) SLIDE_MS = 0;

    var position = 0;

    function step() {
        var trackGap = window.getComputedStyle(track).gap;
        return slider.offsetWidth + (trackGap ? parseFloat(trackGap) || 0 : 0);
    }

    function applyInstant() {
        track.style.transition = 'none';
        track.style.transform = 'translateX(-' + (position * step()) + 'px)';
        void track.offsetWidth;
        track.style.transition = '';
    }

    function applyAnimated() {
        track.style.transform = 'translateX(-' + (position * step()) + 'px)';
    }

    function updateDots() {
        dots.forEach(function (dot, i) {
            dot.classList.toggle('active', i === position);
        });
    }

    function nextSlide() {
        if (position === cardCount - 1) position = 0;
        else position++;
        applyAnimated();
        updateDots();
    }

    function prevSlide() {
        if (position === 0) position = cardCount - 1;
        else position--;
        applyAnimated();
        updateDots();
    }

    function startAutoRotate() {
        stopAutoRotate();
        autoRotateTimer = setInterval(nextSlide, autoRotateInterval);
    }

    function stopAutoRotate() {
        if (autoRotateTimer) {
            clearInterval(autoRotateTimer);
            autoRotateTimer = null;
        }
    }

    if (prevBtn) prevBtn.addEventListener('click', function () {
        prevSlide();
        startAutoRotate();
    });

    if (nextBtn) nextBtn.addEventListener('click', function () {
        nextSlide();
        startAutoRotate();
    });

    dots.forEach(function (dot, i) {
        dot.addEventListener('click', function () {
            position = i;
            applyAnimated();
            updateDots();
            startAutoRotate();
        });
    });

    slider.addEventListener('mouseenter', stopAutoRotate);
    slider.addEventListener('mouseleave', startAutoRotate);
    slider.addEventListener('touchstart', stopAutoRotate, { passive: true });
    slider.addEventListener('touchend', startAutoRotate);

    applyInstant();
    updateDots();
    startAutoRotate();

    window.addEventListener('resize', function () {
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(applyInstant, 120);
    });
})();
