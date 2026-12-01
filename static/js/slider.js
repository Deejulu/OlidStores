/* ==========================================================================
   Olid Stores — Product Image Slider
   --------------------------------------------------------------------------
   Seamless, infinitely looping product slider for the shop page. The card
   set is cloned onto the end of the track, so the last slide flows into
   the first with no visible jump: the track glides on a transform, and
   whenever the clones come into view the position is reset instantly to
   the pixel-identical original. Auto-rotates every 3s; pauses on
   hover/touch; resyncs on resize.
   ========================================================================== */
(function () {
    var slider = document.querySelector('.shop-slider');
    if (!slider) return;

    var track = slider.querySelector('.shop-slider-track');
    var cards = slider.querySelectorAll('.shop-slider-card');
    var prevBtn = slider.querySelector('.shop-slider-arrow-prev');
    var nextBtn = slider.querySelector('.shop-slider-arrow-next');
    var dots = slider.querySelectorAll('.shop-slider-dot');

    var cardCount = cards.length;
    if (cardCount <= 1 || !track) return;

    var SLIDE_MS = 450; // must match the track transition in shop.css
    var autoRotateInterval = 3000; // 3 seconds
    var autoRotateTimer = null;
    var resetTimer = null;
    var resizeTimer = null;

    var reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduceMotion) SLIDE_MS = 0;

    /* Clone the full set so the loop has no end. The clones are only ever
       on screen for a single glide: the position folds back to the matching
       original the moment that glide finishes. */
    for (var c = 0; c < cardCount; c++) {
        track.appendChild(cards[c].cloneNode(true));
    }
    var totalCount = cardCount * 2;

    var position = 0;

    function step() {
        var gap = 0;
        var trackGap = window.getComputedStyle(track).columnGap
            || window.getComputedStyle(track).gap;
        if (trackGap) gap = parseFloat(trackGap) || 0;
        return cards[0].offsetWidth + gap;
    }

    /* Move without animating. The forced reflow commits the no-transition
       state so the next animated move starts from the landed position. */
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
        var active = position % cardCount;
        dots.forEach(function (dot, i) {
            dot.classList.toggle('active', i === active);
        });
    }

    function cancelReset() {
        if (resetTimer) {
            clearTimeout(resetTimer);
            resetTimer = null;
        }
    }

    /* Whenever the clones are showing, fold back to the identical-looking
       originals once the glide has landed. */
    function scheduleReset() {
        cancelReset();
        resetTimer = setTimeout(function () {
            resetTimer = null;
            if (position >= cardCount) {
                position -= cardCount;
                applyInstant();
            }
        }, SLIDE_MS + 60);
    }

    function nextSlide() {
        cancelReset();
        if (position === totalCount - 1) {
            /* One more glide would run off the cloned set: land invisibly
               on the original with the same appearance, then glide into
               the clone zone, which the pending reset folds back. */
            position = cardCount - 1;
            applyInstant();
            position = cardCount;
            applyAnimated();
        } else {
            position++;
            applyAnimated();
        }
        if (position >= cardCount) scheduleReset();
        updateDots();
    }

    function prevSlide() {
        cancelReset();
        if (position === 0) {
            /* The first slide's twin sits at the head of the clone zone:
               jump there invisibly, then glide back one card. */
            position = cardCount;
            applyInstant();
            position = cardCount - 1;
            applyAnimated();
        } else {
            position--;
            applyAnimated();
        }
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

    // Arrow buttons
    if (prevBtn) prevBtn.addEventListener('click', function () {
        prevSlide();
        startAutoRotate();
    });

    if (nextBtn) nextBtn.addEventListener('click', function () {
        nextSlide();
        startAutoRotate();
    });

    // Dots
    dots.forEach(function (dot, i) {
        dot.addEventListener('click', function () {
            cancelReset();
            if (position >= cardCount) {
                /* Fold back to the original set first so a dot never
                   sends the track gliding across the whole loop. */
                position -= cardCount;
                applyInstant();
            }
            if (position !== i) {
                position = i;
                applyAnimated();
            }
            updateDots();
            startAutoRotate();
        });
    });

    // Pause on hover / touch
    slider.addEventListener('mouseenter', stopAutoRotate);
    slider.addEventListener('mouseleave', startAutoRotate);
    slider.addEventListener('touchstart', stopAutoRotate, { passive: true });
    slider.addEventListener('touchend', startAutoRotate);

    // Start
    applyInstant();
    updateDots();
    startAutoRotate();

    // Recalculate on resize
    window.addEventListener('resize', function () {
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(applyInstant, 120);
    });
})();
