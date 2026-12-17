(function () {
    'use strict';

    var root = document.getElementById('fcAssistantGuidance');
    if (!root) return;

    var apiData = null;
    var tourIndex = 0;
    var showingTour = false;
    var expandedTasks = false;
    var loading = false;
    var guideCollapsed = false;
    var refreshPending = false;
    var onboardingRequired = false;
    var tourCompleted = false;
    var guideToggle = document.getElementById('fcAssistantGuidanceToggle');

    function keyFor(prefix) {
        return 'olid_assistant_' + prefix + '_' + apiData.user_id + '_' + apiData.role;
    }

    function updateGuideToggle() {
        if (!guideToggle) return;
        // New vendors with incomplete compulsory onboarding cannot hide the guide.
        if (onboardingRequired && !tourCompleted) {
            guideCollapsed = false;
            guideToggle.disabled = true;
            guideToggle.setAttribute('aria-disabled', 'true');
            root.hidden = false;
        } else {
            guideToggle.disabled = false;
            guideToggle.removeAttribute('aria-disabled');
            guideToggle.setAttribute('aria-expanded', String(!guideCollapsed));
            guideToggle.textContent = guideCollapsed ? 'Show guide' : 'Hide guide';
            root.hidden = guideCollapsed;
        }
    }

    if (guideToggle) {
        guideToggle.addEventListener('click', function () {
            if (onboardingRequired && !tourCompleted) return;
            guideCollapsed = !guideCollapsed;
            root.hidden = guideCollapsed;
            if (apiData) {
                localStorage.setItem(keyFor('guide_collapsed'), guideCollapsed ? '1' : '0');
            }
            updateGuideToggle();
        });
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
        link.addEventListener('click', function () {
            sessionStorage.setItem('fc_restore_panel_after_navigation', '1');
        });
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
        heading.appendChild(makeElement('span', 'fc-assistant-mark', 'O'));

        var copy = makeElement('div', 'fc-assistant-heading-copy');
        copy.appendChild(makeElement(
            'span',
            'fc-assistant-eyebrow',
            apiData.role_label.toUpperCase() + ' Â· GETTING STARTED',
        ));
        var titles = {
            customer: 'Your shopping guide',
            vendor: 'Your shop guide',
            admin: 'Your admin guide',
        };
        copy.appendChild(makeElement(
            'h3',
            'fc-assistant-title',
            titles[apiData.role_label] || 'Your guide',
        ));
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
                sessionStorage.setItem(keyFor('tour_open'), '1');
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
        progressTrack.setAttribute('role', 'progressbar');
        progressTrack.setAttribute('aria-valuemin', '1');
        progressTrack.setAttribute('aria-valuemax', String(steps.length));
        progressTrack.setAttribute('aria-valuenow', String(tourIndex + 1));
        progressTrack.setAttribute(
            'aria-label',
            'Step ' + (tourIndex + 1) + ' of ' + steps.length,
        );
        var progress = makeElement('div', 'fc-assistant-progress-value');
        progress.style.width = ((tourIndex + 1) / steps.length * 100) + '%';
        progressTrack.appendChild(progress);

        var step = steps[tourIndex];
        var top = makeElement('div', 'fc-assistant-tour-top');
        top.appendChild(makeElement('span', 'fc-assistant-tour-label', 'YOUR ' + apiData.role_label.toUpperCase() + ' WALKTHROUGH'));
        tour.appendChild(top);
        tour.appendChild(progressTrack);
        var stepHeading = makeElement('div', 'fc-assistant-step-heading');
        stepHeading.appendChild(makeElement(
            'span',
            'fc-assistant-step-index',
            String(tourIndex + 1).padStart(2, '0'),
        ));
        stepHeading.appendChild(makeElement('strong', 'fc-assistant-tour-title', step.title));
        tour.appendChild(stepHeading);
        tour.appendChild(makeElement('p', 'fc-assistant-step-detail', step.detail));

        var actions = makeElement('div', 'fc-assistant-tour-actions');
        actions.appendChild(makeButton('Tour overview', 'fc-assistant-secondary', function () {
            showingTour = false;
            sessionStorage.removeItem(keyFor('tour_open'));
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
                        sessionStorage.removeItem(keyFor('tour_open'));
                        sessionStorage.removeItem(keyFor('tour_step'));
                        showingTour = false;
                        tourIndex = 0;
                        tourCompleted = true;
                        // Mark the compulsory tour complete on the server so it
                        // cannot be dismissed on another device.
                        fetch('{% url 'core:mark_onboarding_tour_complete' %}', {
                            method: 'POST',
                            headers: {
                                'X-Requested-With': 'XMLHttpRequest',
                                'X-CSRFToken': document.querySelector('[name=csrfmiddlewaretoken]')?.value || '',
                            },
                            credentials: 'same-origin',
                        }).then(function () {
                            updateGuideToggle();
                            render();
                        });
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
        root.hidden = guideCollapsed;
        if (showingTour) renderTour();
        else renderOverview();
    }

    function loadGuidance() {
        if (loading) {
            refreshPending = true;
            return;
        }
        loading = true;
        var requestedMode = root.dataset.mode || 'customer';
        var params = new URLSearchParams({
            page: root.dataset.currentPath || '',
            mode: requestedMode,
        });
        fetch(root.dataset.contextUrl + '?' + params.toString(), {
            headers: { 'Accept': 'application/json' },
            credentials: 'same-origin'
        })
            .then(function (response) {
                if (!response.ok) throw new Error('Could not load assistant guidance.');
                return response.json();
            })
            .then(function (data) {
                if (requestedMode !== (root.dataset.mode || 'customer')) return;
                apiData = data;
                onboardingRequired = !!data.onboarding_required;
                tourCompleted = !!data.onboarding_tour_completed;
                var savedCollapseState = localStorage.getItem(keyFor('guide_collapsed'));
                if (savedCollapseState !== null) {
                    guideCollapsed = savedCollapseState === '1';
                }
                // New vendors with incomplete compulsory onboarding: always show
                // the guide and start the walkthrough automatically.
                if (onboardingRequired && !tourCompleted) {
                    guideCollapsed = false;
                    showingTour = true;
                    sessionStorage.setItem(keyFor('tour_open'), '1');
                    sessionStorage.setItem(keyFor('tour_step'), '0');
                    tourIndex = 0;
                }
                updateGuideToggle();
                var savedStep = parseInt(sessionStorage.getItem(keyFor('tour_step')) || '0', 10);
                tourIndex = Number.isFinite(savedStep) ? Math.max(savedStep, 0) : 0;
                showingTour = sessionStorage.getItem(keyFor('tour_open')) === '1';
                render();


            })
            .catch(function () {
                if (requestedMode !== (root.dataset.mode || 'customer')) return;
                root.replaceChildren();
                root.appendChild(makeElement(
                    'p',
                    'fc-assistant-empty',
                    'Your account updates are temporarily unavailable.',
                ));
            })
            .finally(function () {
                loading = false;
                if (refreshPending) {
                    refreshPending = false;
                    loadGuidance();
                }
            });
    }

    var panel = document.getElementById('fcPanel');
    document.addEventListener('fc-chat-mode-change', loadGuidance);
    if (panel && window.MutationObserver) {
        new MutationObserver(function () {
            if (panel.classList.contains('open')) loadGuidance();
        }).observe(panel, { attributes: true, attributeFilter: ['class'] });
    }
    // Always load guidance for authenticated users so the compulsory
    // onboarding modal shows even if the chat panel is never opened.
    loadGuidance();
})();
