(function () {
    'use strict';

    var root = document.getElementById('fcAssistantGuidance');
    if (!root) return;

    var contextUrl = root.dataset.contextUrl + '?page=' + encodeURIComponent(root.dataset.currentPath);
    var apiData = null;
    var tourIndex = 0;
    var showingTour = false;
    var expandedTasks = false;
    var loading = false;

    function keyFor(prefix) {
        return 'olid_assistant_' + prefix + '_' + apiData.user_id + '_' + apiData.role;
    }

    function makeElement(tag, className, text) {
        var element = document.createElement(tag);
        if (className) element.className = className;
        if (text) element.textContent = text;
        return element;
    }

    function makeLink(url, label, className) {
        var link = makeElement('a', className, label);
        link.href = url;
        return link;
    }

    function makeButton(label, className, onClick) {
        var button = makeElement('button', className, label);
        button.type = 'button';
        button.addEventListener('click', onClick);
        return button;
    }

    function renderHeading(countLabel) {
        var heading = makeElement('div', 'fc-assistant-heading');
        heading.appendChild(makeElement('span', 'fc-assistant-mark', 'G'));

        var copy = makeElement('div', 'fc-assistant-heading-copy');
        copy.appendChild(makeElement('span', 'fc-assistant-eyebrow', 'GEM · YOUR GUIDE'));
        copy.appendChild(makeElement('h3', 'fc-assistant-title', 'Your account updates'));
        heading.appendChild(copy);

        if (countLabel) {
            heading.appendChild(makeElement('span', 'fc-assistant-count', countLabel));
        }
        root.appendChild(heading);
    }

    function renderTask(task, featured) {
        var item = makeElement('div', featured ? 'fc-assistant-featured' : 'fc-assistant-task-row');
        var copy = makeElement('div', 'fc-assistant-task-copy');
        copy.appendChild(makeElement('strong', 'fc-assistant-task-title', task.title));
        copy.appendChild(makeElement('p', 'fc-assistant-task-detail', task.detail));
        item.appendChild(copy);
        item.appendChild(makeLink(
            task.url,
            task.action,
            featured ? 'fc-assistant-task-link' : '',
        ));
        return item;
    }

    function renderOverview() {
        var tasks = apiData.tasks;
        var countLabel = tasks.length
            ? tasks.length + (tasks.length === 1 ? ' item' : ' items')
            : 'All caught up';
        renderHeading(countLabel);

        if (tasks.length) {
            root.appendChild(renderTask(tasks[0], true));

            if (tasks.length > 1) {
                var taskToggle = makeButton(
                    expandedTasks ? 'Hide other updates' : 'View all ' + tasks.length + ' updates',
                    'fc-assistant-secondary',
                    function () {
                        expandedTasks = !expandedTasks;
                        render();
                    },
                );
                taskToggle.setAttribute('aria-expanded', String(expandedTasks));
                root.appendChild(taskToggle);

                if (expandedTasks) {
                    var list = makeElement('div', 'fc-assistant-task-list');
                    tasks.slice(1).forEach(function (task) {
                        list.appendChild(renderTask(task, false));
                    });
                    root.appendChild(list);
                }
            }
        } else {
            root.appendChild(makeElement(
                'p',
                'fc-assistant-empty',
                "You're all caught up. Take a quick tour to explore the site.",
            ));
        }

        var actions = makeElement('div', 'fc-assistant-actions');
        var completed = localStorage.getItem(keyFor('tour_complete')) === '1';
        var savedStep = parseInt(sessionStorage.getItem(keyFor('tour_step')) || '0', 10);
        var tourLabel = completed
            ? 'Repeat the tour'
            : (savedStep > 0 ? 'Continue the tour' : 'Take a quick tour');

        actions.appendChild(makeButton(
            tourLabel,
            'fc-assistant-primary',
            function () {
                if (completed) {
                    localStorage.removeItem(keyFor('tour_complete'));
                    tourIndex = 0;
                } else {
                    tourIndex = Number.isFinite(savedStep) ? Math.max(savedStep, 0) : 0;
                }
                showingTour = true;
                sessionStorage.setItem(keyFor('tour_started'), '1');
                sessionStorage.setItem(keyFor('tour_step'), String(tourIndex));
                render();
            },
        ));
        root.appendChild(actions);
    }

    function renderTour() {
        var steps = apiData.tour_steps;
        if (!steps.length) {
            renderOverview();
            return;
        }

        tourIndex = Math.min(Math.max(tourIndex, 0), steps.length - 1);
        renderHeading('STEP ' + (tourIndex + 1) + ' OF ' + steps.length);

        var tour = makeElement('div', 'fc-assistant-tour-view');
        var progressTrack = makeElement('div', 'fc-assistant-progress-track');
        var progress = makeElement('div', 'fc-assistant-progress-value');
        progress.style.width = ((tourIndex + 1) / steps.length * 100) + '%';
        progressTrack.appendChild(progress);

        var step = steps[tourIndex];
        var top = makeElement('div', 'fc-assistant-tour-top');
        top.appendChild(makeElement('span', 'fc-assistant-tour-label', apiData.role_label + ' walkthrough'));
        top.appendChild(makeElement('span', 'fc-assistant-tour-progress', (tourIndex + 1) + ' / ' + steps.length));
        tour.appendChild(top);
        tour.appendChild(progressTrack);
        tour.appendChild(makeElement('strong', 'fc-assistant-tour-title', step.title));
        tour.appendChild(makeElement('p', 'fc-assistant-step-detail', step.detail));

        var actions = makeElement('div', 'fc-assistant-tour-actions');
        actions.appendChild(makeButton('Back to updates', 'fc-assistant-secondary', function () {
            showingTour = false;
            sessionStorage.removeItem(keyFor('tour_started'));
            render();
        }));
        actions.appendChild(makeLink(step.url, step.action, 'fc-assistant-task-link'));
        tour.appendChild(actions);

        var controls = makeElement('div', 'fc-assistant-tour-controls');
        controls.appendChild(makeButton('Previous', '', function () {
            tourIndex = Math.max(0, tourIndex - 1);
            sessionStorage.setItem(keyFor('tour_step'), String(tourIndex));
            render();
        }));
        controls.lastChild.disabled = tourIndex === 0;
        controls.appendChild(makeButton(
            tourIndex === steps.length - 1 ? 'Finish tour' : 'Next step',
            '',
            function () {
                if (tourIndex === steps.length - 1) {
                    localStorage.setItem(keyFor('tour_complete'), '1');
                    sessionStorage.removeItem(keyFor('tour_started'));
                    sessionStorage.removeItem(keyFor('tour_step'));
                    showingTour = false;
                    tourIndex = 0;
                } else {
                    tourIndex += 1;
                    sessionStorage.setItem(keyFor('tour_step'), String(tourIndex));
                }
                render();
            },
        ));
        tour.appendChild(controls);
        root.appendChild(tour);
    }

    function render() {
        root.replaceChildren();
        root.hidden = false;
        if (showingTour) renderTour();
        else renderOverview();
    }

    function loadGuidance() {
        if (loading) return;
        loading = true;
        fetch(contextUrl, {
            headers: { 'Accept': 'application/json' },
            credentials: 'same-origin'
        })
            .then(function (response) {
                if (!response.ok) throw new Error('Could not load assistant guidance.');
                return response.json();
            })
            .then(function (data) {
                apiData = data;
                var savedStep = parseInt(sessionStorage.getItem(keyFor('tour_step')) || '0', 10);
                tourIndex = Number.isFinite(savedStep) ? Math.max(savedStep, 0) : 0;
                showingTour = sessionStorage.getItem(keyFor('tour_started')) === '1';
                render();
            })
            .catch(function () {
                root.replaceChildren();
                root.appendChild(makeElement(
                    'p',
                    'fc-assistant-empty',
                    'Your account updates are temporarily unavailable.',
                ));
            })
            .finally(function () {
                loading = false;
            });
    }

    var panel = document.getElementById('fcPanel');
    if (panel && window.MutationObserver) {
        new MutationObserver(function () {
            if (panel.classList.contains('open')) loadGuidance();
        }).observe(panel, { attributes: true, attributeFilter: ['class'] });
    }
})();
