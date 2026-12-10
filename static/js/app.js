/**
 * Клиентское веб-приложение АИС Адаптивного обучения (БГУИР, Кафедра ИТАС)
 * Архитектура: SPA на чистом JavaScript (ES6) + Bootstrap 5 + Chart.js
 * Реализует мультиязычность, таймер тестирования, корзину и аналитический дашборд.
 */

// ==============================================================================
// 1. СЛОВАРЬ МУЛЬТИЯЗЫЧНОСТИ (RU / EN)
// ==============================================================================
const I18N = {
  ru: {
    nav_home: "Главная",
    nav_catalog: "Каталог курсов",
    nav_cabinet: "Личный кабинет",
    nav_adaptive: "Входной тест",
    nav_my_courses: "Моё обучение",
    nav_mentor: "Панель ментора",
    nav_admin: "Аналитика и администрирование",
    btn_login: "Войти",
    btn_logout: "Выйти",
    home_title: "С чего начнём?",
    home_subtitle: "Войди, если уже с нами, или создай аккаунт — дальше наши адаптивные алгоритмы и помощники подхватят по дороге.",
    home_have_account: "У меня есть аккаунт",
    home_create_account: "Создать новый аккаунт",
    demo_quick_login: "Быстрый демо-вход для защиты:",
    feat_adaptive_title: "Адаптивная траектория",
    feat_adaptive_desc: "Входное тестирование диагностирует ваш уровень знаний по шкале БГУИР и подбирает персональный учебный план.",
    feat_db_title: "Чистый SQL и PostgreSQL 15",
    feat_db_desc: "23 таблицы в 3-й нормальной форме, ACID-транзакции, защита от SQL-инъекций и отсутствие тяжелых ORM.",
    feat_reports_title: "Отчеты и сертификаты",
    feat_reports_desc: "Генерация официальных сертификатов в PDF, ведомостей успеваемости в Excel и аналитики в Word.",
    catalog_title: "Каталог образовательных программ",
    catalog_subtitle: "Выберите программу или пройдите входной тест для автоматического подбора",
    btn_pass_test: "Пройти адаптивный тест",
    all_competencies: "Все компетенции",
    all_levels: "Все уровни подготовки",
    my_courses_title: "Моя образовательная траектория",
    my_courses_subtitle: "Отслеживайте освоение модулей и скачивайте официальные сертификаты БГУИР",
    add_to_cart: "В корзину",
    in_cart: "В корзине",
    modules_count: "модулей",
    mentor: "Ментор",
    level: "Уровень",
    cabinet_bonus: "Бонусный баланс",
    cabinet_bonus_hint: "BYN · кэшбэк 5% с покупок и награды за курсы",
    cabinet_spend: "Потратить на курс",
    cabinet_activity: "Активность за последний год",
    cabinet_skills: "Матрица освоенных компетенций",
    cabinet_orders: "История заказов, скидок и бонусов",
    cabinet_broadcast: "Системная рассылка e-mail"
  },
  en: {
    nav_home: "Home",
    nav_catalog: "Course Catalog",
    nav_cabinet: "My Cabinet",
    nav_adaptive: "Placement Test",
    nav_my_courses: "My Learning",
    nav_mentor: "Mentor Panel",
    nav_admin: "Analytics & Admin",
    btn_login: "Sign In",
    btn_logout: "Sign Out",
    home_title: "Where Shall We Start?",
    home_subtitle: "Sign in if you are already with us, or create an account — our adaptive algorithms will guide you along the way.",
    home_have_account: "I have an account",
    home_create_account: "Create new account",
    demo_quick_login: "Quick demo sign-in for defense:",
    feat_adaptive_title: "Adaptive Learning Track",
    feat_adaptive_desc: "Entry test diagnoses your skill level according to BSUIR criteria and builds a personalized learning plan.",
    feat_db_title: "Pure SQL & PostgreSQL 15",
    feat_db_desc: "18 tables in 3NF, ACID transactions, full SQL-injection protection, and no heavy ORMs.",
    feat_reports_title: "Reports & Certificates",
    feat_reports_desc: "Automated generation of official PDF certificates, Excel gradebooks, and Word analytical briefs.",
    catalog_title: "Course Catalogue",
    catalog_subtitle: "Choose a program or take the adaptive test for personalized recommendations",
    btn_pass_test: "Take Adaptive Test",
    all_competencies: "All competencies",
    all_levels: "All qualification levels",
    my_courses_title: "My Educational Trajectory",
    my_courses_subtitle: "Track completed modules and download official BSUIR certificates",
    add_to_cart: "Add to Cart",
    in_cart: "In Cart",
    modules_count: "modules",
    mentor: "Mentor",
    level: "Level",
    cabinet_bonus: "Bonus Balance",
    cabinet_bonus_hint: "BYN · 5% cashback on purchases and course rewards",
    cabinet_spend: "Spend on a Course",
    cabinet_activity: "Activity Over the Last Year",
    cabinet_skills: "Acquired Competencies Matrix",
    cabinet_orders: "Orders, Discounts and Bonuses History",
    cabinet_broadcast: "System E-mail Broadcast"
  }
};

let currentLang = 'ru';
let currentUser = null;
let currentCart = null;
let testTimerInterval = null;
let activeTestId = null;
let activeTestQuestions = [];
let chartInstances = {};

// ==============================================================================
// 2. ИНИЦИАЛИЗАЦИЯ И СЕТЕВЫЕ МЕТОДЫ
// ==============================================================================
document.addEventListener('DOMContentLoaded', async () => {
  applyLanguage(currentLang);
  await checkAuth();
  await loadCompetenciesAndLevels();
  navigate('catalog');
});

async function apiRequest(endpoint, method = 'GET', body = null) {
  const options = {
    method,
    headers: { 'Content-Type': 'application/json' }
  };
  if (body) {
    options.body = JSON.stringify(body);
  }
  const res = await fetch(endpoint, options);
  const data = await res.json();
  if (!res.ok) {
    const err = new Error(data.error || 'Ошибка запроса к серверу');
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data;
}

function esc(value) {
  return String(value === null || value === undefined ? '' : value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function showToast(message, isError = false) {
  const toastEl = document.getElementById('appToast');
  const msgEl = document.getElementById('toastMessage');
  msgEl.textContent = message;
  toastEl.className = `toast align-items-center text-white border-0 ${isError ? 'bg-danger' : 'bg-primary'}`;
  const toast = new bootstrap.Toast(toastEl);
  toast.show();
}

// ==============================================================================
// 3. МУЛЬТИЯЗЫЧНОСТЬ
// ==============================================================================
function switchLanguage(lang) {
  currentLang = lang;
  document.getElementById('langRuBtn').classList.toggle('active', lang === 'ru');
  document.getElementById('langEnBtn').classList.toggle('active', lang === 'en');
  applyLanguage(lang);
  if (currentUser) {
    apiRequest('/api/auth/lang', 'POST', { lang }).catch(() => {});
  }
}

function applyLanguage(lang) {
  const dict = I18N[lang] || I18N.ru;
  document.querySelectorAll('[data-i18n]').forEach(el => {
    const key = el.getAttribute('data-i18n');
    if (dict[key]) {
      el.textContent = dict[key];
    }
  });
}

// ==============================================================================
// 4. НАВИГАЦИЯ ПО РАЗДЕЛАМ (SPA)
// ==============================================================================
const SECTION_ROLES = {
  'adaptive-test': ['STUDENT'],
  'my-courses': ['STUDENT'],
  'mentor-courses': ['MENTOR', 'ADMIN'],
  'admin-dashboard': ['ADMIN']
};
let pendingSection = null;

function sectionAllowed(sectionId, role) {
  const allowed = SECTION_ROLES[sectionId];
  return !allowed || allowed.includes(role);
}

function defaultSectionFor(role) {
  if (role === 'ADMIN') return 'admin-dashboard';
  if (role === 'MENTOR') return 'mentor-courses';
  return 'catalog';
}

function requireAuth(sectionId) {
  if (!currentUser) {
    pendingSection = sectionId;
    openAuthModal('login');
    return false;
  }
  if (!sectionAllowed(sectionId, currentUser.role)) {
    showToast('Недостаточно прав для этого раздела', true);
    return false;
  }
  navigate(sectionId);
  return true;
}

function goAfterLogin() {
  const target = pendingSection;
  pendingSection = null;
  if (target && sectionAllowed(target, currentUser.role)) {
    navigate(target);
    return;
  }
  navigate(defaultSectionFor(currentUser.role));
}

function navigate(sectionId) {
  if (!currentUser && SECTION_ROLES[sectionId]) {
    pendingSection = sectionId;
    openAuthModal('login');
    return;
  }
  if (currentUser && !sectionAllowed(sectionId, currentUser.role)) {
    showToast('Недостаточно прав для этого раздела', true);
    navigate('catalog');
    return;
  }

  document.querySelectorAll('.view-section').forEach(sec => sec.classList.add('d-none'));
  const target = document.getElementById(`section-${sectionId}`);
  if (target) {
    target.classList.remove('d-none');
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  // Обновляем активный класс в меню
  document.querySelectorAll('#navLinks .nav-link').forEach(link => link.classList.remove('active'));

  if (sectionId === 'catalog') {
    loadCatalogCourses();
  } else if (sectionId === 'my-courses') {
    loadMyCourses();
    loadStudentCabinet();
  } else if (sectionId === 'mentor-courses') {
    loadMentorCourses();
  } else if (sectionId === 'admin-dashboard') {
    loadAdminDashboard();
  } else if (sectionId === 'adaptive-test') {
    resetTestStep();
  }
}

// ==============================================================================
// 5. АУТЕНТИФИКАЦИЯ И УПРАВЛЕНИЕ РОЛЯМИ
// ==============================================================================
async function checkAuth() {
  try {
    const data = await apiRequest('/api/auth/me');
    currentUser = data.user;
    updateUserUI();
    if (currentUser) {
      if (currentUser.preferred_language) {
        switchLanguage(currentUser.preferred_language);
      }
      loadCartBadge();
    }
  } catch (e) {
    currentUser = null;
    updateUserUI();
  }
}

function updateUserUI() {
  const authNav = document.getElementById('authNavBlock');
  const studentOnly = document.querySelectorAll('.student-only');
  const mentorOnly = document.querySelectorAll('.mentor-only');
  const adminOnly = document.querySelectorAll('.admin-only');
  const guestOnly = document.querySelectorAll('.guest-only');

  studentOnly.forEach(el => el.classList.add('d-none'));
  mentorOnly.forEach(el => el.classList.add('d-none'));
  adminOnly.forEach(el => el.classList.add('d-none'));

  if (!currentUser) {
    guestOnly.forEach(el => el.classList.remove('d-none'));
    authNav.innerHTML = `
      <button class="btn btn-warning text-dark fw-semibold btn-sm px-3" onclick="openAuthModal('login')">
        <i class="bi bi-box-arrow-in-right me-1"></i> <span data-i18n="btn_login">${I18N[currentLang].btn_login}</span>
      </button>
    `;
    return;
  }

  guestOnly.forEach(el => el.classList.add('d-none'));

  if (currentUser.role === 'STUDENT') {
    studentOnly.forEach(el => el.classList.remove('d-none'));
  } else if (currentUser.role === 'MENTOR') {
    mentorOnly.forEach(el => el.classList.remove('d-none'));
  } else if (currentUser.role === 'ADMIN') {
    mentorOnly.forEach(el => el.classList.remove('d-none'));
    adminOnly.forEach(el => el.classList.remove('d-none'));
  }

  const roleBadgeColor = currentUser.role === 'ADMIN' ? 'bg-danger' : (currentUser.role === 'MENTOR' ? 'bg-warning text-dark' : 'bg-info text-dark');

  authNav.innerHTML = `
    <div class="dropdown">
      <button class="btn btn-outline-light btn-sm dropdown-toggle d-flex align-items-center gap-2" data-bs-toggle="dropdown">
        <i class="bi bi-person-circle"></i>
        <span>${currentUser.full_name.split(' ')[0]}</span>
        <span class="badge ${roleBadgeColor} fs-8">${currentUser.role}</span>
      </button>
      <ul class="dropdown-menu dropdown-menu-end shadow border-0">
        <li><h6 class="dropdown-header">${currentUser.full_name}</h6></li>
        <li><span class="dropdown-item-text text-muted small">${currentUser.email}</span></li>
        <li><hr class="dropdown-divider"></li>
        <li>
          <a class="dropdown-item text-danger" href="#" onclick="logoutUser()">
            <i class="bi bi-box-arrow-right me-2"></i>${I18N[currentLang].btn_logout}
          </a>
        </li>
      </ul>
    </div>
  `;
}

let authMode = 'login';
function openAuthModal(mode = 'login') {
  authMode = mode;
  const modalTitle = document.getElementById('authModalTitle');
  const nameField = document.getElementById('nameFieldGroup');
  const roleField = document.getElementById('roleFieldGroup');
  const notice = document.getElementById('registerNotice');
  const forgotBlock = document.getElementById('forgotBlock');
  const submitBtn = document.getElementById('authSubmitBtn');
  const toggleLink = document.getElementById('authToggleLink');

  if (roleField) roleField.style.display = "none";

  if (mode === 'register') {
    modalTitle.textContent = "Регистрация нового пользователя";
    nameField.style.display = "block";
    if (notice) notice.classList.remove('d-none');
    if (forgotBlock) forgotBlock.classList.add('d-none');
    submitBtn.textContent = "Зарегистрироваться";
    toggleLink.textContent = "Уже есть аккаунт? Войти";
  } else {
    modalTitle.textContent = "Вход в систему";
    nameField.style.display = "none";
    if (notice) notice.classList.add('d-none');
    if (forgotBlock) forgotBlock.classList.remove('d-none');
    submitBtn.textContent = "Войти";
    toggleLink.textContent = "Нет аккаунта? Зарегистрироваться";
  }

  const modal = new bootstrap.Modal(document.getElementById('authModal'));
  modal.show();
}

function toggleAuthMode() {
  openAuthModal(authMode === 'login' ? 'register' : 'login');
}

async function handleAuthSubmit(e) {
  e.preventDefault();
  const email = document.getElementById('authEmailInput').value.trim();
  const password = document.getElementById('authPasswordInput').value;
  const full_name = document.getElementById('authNameInput').value.trim();

  try {
    if (authMode === 'register') {
      // Роль не отправляется: сервер всегда создаёт STUDENT
      const res = await apiRequest('/api/auth/register', 'POST', { email, password, full_name });
      bootstrap.Modal.getInstance(document.getElementById('authModal')).hide();
      showVerifyModal(email);
      showToast(res.message || 'Проверьте почту и введите код подтверждения');
      return;
    }
    const res = await apiRequest('/api/auth/login', 'POST', { email, password });
    currentUser = res.user;
    bootstrap.Modal.getInstance(document.getElementById('authModal')).hide();
    updateUserUI();
    loadCartBadge();
    goAfterLogin();
    showToast("Успешный вход в систему!");
  } catch (err) {
    if (err.data && err.data.needs_verification) {
      bootstrap.Modal.getInstance(document.getElementById('authModal')).hide();
      showVerifyModal(err.data.email || email);
      showToast(err.message, true);
      return;
    }
    showToast(err.message, true);
  }
}

async function quickLogin(email, password) {
  try {
    const res = await apiRequest('/api/auth/login', 'POST', { email, password });
    currentUser = res.user;
    const modal = bootstrap.Modal.getInstance(document.getElementById('authModal'));
    if (modal) modal.hide();
    updateUserUI();
    loadCartBadge();
    showToast(`Вы вошли как ${currentUser.full_name} (${currentUser.role})`);
    goAfterLogin();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function logoutUser() {
  await apiRequest('/api/auth/logout', 'POST');
  currentUser = null;
  pendingSection = null;
  updateUserUI();
  navigate('catalog');
  showToast("Вы успешно вышли из системы.");
}

// ==============================================================================
// 6. КАТАЛОГ КУРСОВ И СПРАВОЧНИКИ
// ==============================================================================
let allCompetencies = [];
let allLevels = [];

async function loadCompetenciesAndLevels() {
  try {
    allCompetencies = await apiRequest('/api/competencies');
    allLevels = await apiRequest('/api/levels');

    const compSelect = document.getElementById('catalogCompSelect');
    const testCompSelect = document.getElementById('testCompSelect');
    compSelect.innerHTML = `<option value="">Все компетенции</option>`;
    testCompSelect.innerHTML = ``;

    allCompetencies.forEach(c => {
      compSelect.innerHTML += `<option value="${c.competency_id}">${c.name}</option>`;
      testCompSelect.innerHTML += `<option value="${c.competency_id}">${c.name}</option>`;
    });

    const levelSelect = document.getElementById('catalogLevelSelect');
    levelSelect.innerHTML = `<option value="">Все уровни подготовки</option>`;
    allLevels.forEach(l => {
      levelSelect.innerHTML += `<option value="${l.level_id}">${l.name} (${l.min_percent}% - ${l.max_percent}%)</option>`;
    });
  } catch (err) {
    console.error("Ошибка загрузки справочников:", err);
  }
}

async function loadCatalogCourses() {
  filterCourses();
}

async function filterCourses() {
  const search = document.getElementById('catalogSearchInput').value;
  const compId = document.getElementById('catalogCompSelect').value;
  const levelId = document.getElementById('catalogLevelSelect').value;
  const sortBy = document.getElementById('catalogSortSelect').value;

  const params = new URLSearchParams();
  if (search) params.append('search', search);
  if (compId) params.append('competency_id', compId);
  if (levelId) params.append('level_id', levelId);
  if (sortBy) params.append('sort_by', sortBy);

  try {
    const courses = await apiRequest(`/api/courses?${params.toString()}`);
    renderCoursesGrid(courses);
  } catch (err) {
    console.error(err);
  }
}

function renderCoursesGrid(courses) {
  const grid = document.getElementById('coursesGrid');
  if (!courses || courses.length === 0) {
    grid.innerHTML = `
      <div class="col-12 text-center py-5">
        <i class="bi bi-inbox fs-1 text-muted"></i>
        <h5 class="mt-3 text-muted">Курсы по заданным критериям не найдены</h5>
      </div>
    `;
    return;
  }

  grid.innerHTML = courses.map(c => `
    <div class="col-md-6 col-lg-4">
      <div class="card h-100 course-card rounded-4 p-4 shadow-sm bg-white d-flex flex-column justify-content-between">
        <div>
          <div class="d-flex justify-content-between align-items-start mb-2">
            <span class="course-badge-level level-${c.level_id}">${esc(c.level_name)}</span>
            <span class="fw-bold fs-5 text-primary">${Number(c.price_byn).toFixed(2)} BYN</span>
          </div>
          <h5 class="fw-bold text-dark mb-2">${esc(c.title)}</h5>
          <p class="text-muted small mb-3">${esc(c.description)}</p>
        </div>

        <div>
          <div class="border-top pt-3 mb-3 d-flex justify-content-between text-muted small">
            <span><i class="bi bi-layers me-1"></i>${c.modules_count} модулей</span>
            <span><i class="bi bi-person me-1"></i>${esc((c.mentor_name || '').split(' ')[0])}</span>
          </div>
          <button class="btn btn-primary w-100 fw-semibold" onclick="handleAddToCart(${c.course_id})">
            <i class="bi bi-cart-plus me-1"></i> В корзину
          </button>
        </div>
      </div>
    </div>
  `).join('');
}

// ==============================================================================
// 7. КОРЗИНА И ОФОРМЛЕНИЕ ЗАКАЗА (ТРАНЗАКЦИЯ ACID)
// ==============================================================================
async function loadCartBadge() {
  if (!currentUser) return;
  try {
    const cart = await apiRequest('/api/cart');
    document.getElementById('cartBadge').textContent = cart.count || 0;
  } catch (e) {}
}

async function handleAddToCart(courseId) {
  if (!currentUser) {
    openAuthModal('login');
    return;
  }
  try {
    await apiRequest('/api/cart/add', 'POST', { course_id: courseId });
    showToast("Курс добавлен в корзину!");
    loadCartBadge();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function openCartModal() {
  await renderCart();
  const modal = new bootstrap.Modal(document.getElementById('cartModal'));
  modal.show();
}

async function renderCart() {
  const curr = document.getElementById('cartCurrencySelect').value || 'BYN';
  const promo = document.getElementById('cartPromoInput').value;
  try {
    const cart = await apiRequest(`/api/cart?currency=${curr}&promo=${encodeURIComponent(promo)}`);
    currentCart = cart;
    syncCartBonusUI(cart);

    const listEl = document.getElementById('cartItemsList');
    if (cart.count === 0) {
      listEl.innerHTML = `<div class="text-center py-4 text-muted">Ваша корзина пуста</div>`;
      document.getElementById('cartFinalTotalDisplay').textContent = `0.00 ${curr}`;
      document.getElementById('cartBynEquivalent').textContent = '';
      document.getElementById('checkoutBtn').disabled = true;
      document.getElementById('cartBonusHint').textContent = '';
      return;
    }

    document.getElementById('checkoutBtn').disabled = false;
    listEl.innerHTML = cart.items.map(item => `
      <div class="d-flex justify-content-between align-items-center py-3 border-bottom">
        <div>
          <h6 class="fw-bold mb-1">${item.title}</h6>
          <span class="badge bg-light text-dark me-2">${item.competency_name}</span>
          <span class="badge bg-primary bg-opacity-10 text-primary">${item.level_name}</span>
        </div>
        <div class="d-flex align-items-center gap-3">
          <span class="fw-bold fs-5">${item.price_original.toFixed(2)} ${curr}</span>
          <button class="btn btn-outline-danger btn-sm" onclick="handleRemoveFromCart(${item.course_id})">
            <i class="bi bi-trash"></i>
          </button>
        </div>
      </div>
    `).join('');

    const bonusCheck = document.getElementById('useBonusCheck');
    const useBonus = (bonusCheck && bonusCheck.checked)
      ? Math.min(Number(cart.max_bonus_byn || 0), Number(cart.total_byn || 0))
      : 0;
    const rate = Number(cart.exchange_rate || 1);
    const payableByn = Math.max(0, Number(cart.total_byn || 0) - useBonus);
    const payableOriginal = Math.max(0, Number(cart.total_original || 0) - useBonus / rate);

    let totalStr = `${payableOriginal.toFixed(2)} ${curr}`;
    if (cart.discount_percent > 0) {
      totalStr += ` (скидка ${cart.discount_percent}%)`;
    }
    document.getElementById('cartFinalTotalDisplay').textContent = totalStr;

    if (curr !== 'BYN') {
      document.getElementById('cartBynEquivalent').textContent = `Эквивалент: ${payableByn.toFixed(2)} BYN`;
    } else {
      document.getElementById('cartBynEquivalent').textContent = '';
    }

    const hintEl = document.getElementById('cartBonusHint');
    if (hintEl) {
      if (useBonus > 0) {
        hintEl.textContent = `Будет списано ${useBonus.toFixed(2)} BYN. Кэшбэк 5%: +${(payableByn * 0.05).toFixed(2)} BYN`;
      } else if (Number(cart.max_bonus_byn || 0) > 0) {
        hintEl.textContent = `Доступно к списанию: ${Number(cart.max_bonus_byn).toFixed(2)} BYN`;
      } else {
        hintEl.textContent = '';
      }
    }

    document.getElementById('cartBadge').textContent = cart.count;
  } catch (err) {
    showToast(err.message, true);
  }
}

async function applyCartPromo() {
  await renderCart();
  if (currentCart && currentCart.discount_percent > 0) {
    showToast(`Промокод применён! Скидка ${currentCart.discount_percent}%`);
  } else {
    showToast("Промокод не найден или срок его действия истек", true);
  }
}

function changeCartCurrency() {
  renderCart();
}

async function handleRemoveFromCart(courseId) {
  try {
    await apiRequest('/api/cart/remove', 'POST', { course_id: courseId });
    renderCart();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function checkoutCart() {
  const curr = document.getElementById('cartCurrencySelect').value || 'BYN';
  const promo = document.getElementById('cartPromoInput').value;
  const bonusCheck = document.getElementById('useBonusCheck');
  const useBonus = (bonusCheck && bonusCheck.checked && currentCart)
    ? Math.min(Number(currentCart.max_bonus_byn || 0), Number(currentCart.total_byn || 0))
    : 0;
  try {
    const res = await apiRequest('/api/cart/checkout', 'POST', {
      currency_code: curr,
      promo_code: promo,
      use_bonus_byn: useBonus
    });
    bootstrap.Modal.getInstance(document.getElementById('cartModal')).hide();
    const o = res.order;
    let msg = 'Заказ №' + o.order_id + ' оплачен. Курсы зачислены.';
    if (o.bonus_earned_byn > 0) msg += ' Кэшбэк: +' + Number(o.bonus_earned_byn).toFixed(2) + ' BYN.';
    showToast(msg);
    loadCartBadge();
    navigate('my-courses');
  } catch (err) {
    showToast(err.message, true);
  }
}

// ==============================================================================
// 8. АДАПТИВНОЕ ВХОДНОЕ ТЕСТИРОВАНИЕ С ТАЙМЕРОМ
// ==============================================================================
function resetTestStep() {
  clearInterval(testTimerInterval);
  document.getElementById('testSelectionStep').classList.remove('d-none');
  document.getElementById('testActiveStep').classList.add('d-none');
  document.getElementById('testResultStep').classList.add('d-none');
}

async function startAdaptiveTest() {
  if (!currentUser) {
    openAuthModal('login');
    return;
  }
  const compId = document.getElementById('testCompSelect').value;
  try {
    const test = await apiRequest(`/api/tests/entry/${compId}`);
    activeTestId = test.test_id;
    activeTestQuestions = test.questions;

    document.getElementById('testTitleDisplay').textContent = test.title;
    renderTestQuestions(test.questions);

    // Запуск таймера
    startTestTimer(test.time_limit_min || 10);

    document.getElementById('testSelectionStep').classList.add('d-none');
    document.getElementById('testActiveStep').classList.remove('d-none');
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderTestQuestions(questions) {
  const container = document.getElementById('testQuestionsContainer');
  container.innerHTML = questions.map((q, idx) => `
    <div class="question-box shadow-sm">
      <div class="d-flex justify-content-between align-items-center mb-3">
        <span class="badge bg-primary">Вопрос ${idx + 1} из ${questions.length}</span>
        <span class="badge bg-light text-dark">${q.points} баллов (сложность: ${q.difficulty}/3)</span>
      </div>
      <h6 class="fw-bold mb-3">${q.question_text}</h6>
      <div class="options-list">
        ${q.options.map(opt => `
          <div>
            <input type="radio" class="btn-check" name="q_${q.question_id}" id="opt_${opt.option_id}" value="${opt.option_id}">
            <label class="option-label" for="opt_${opt.option_id}">
              ${opt.option_text}
            </label>
          </div>
        `).join('')}
      </div>
    </div>
  `).join('');
}

function startTestTimer(minutes) {
  clearInterval(testTimerInterval);
  let totalSeconds = minutes * 60;
  const timerEl = document.getElementById('testTimer');

  testTimerInterval = setInterval(() => {
    totalSeconds--;
    const m = Math.floor(totalSeconds / 60);
    const s = totalSeconds % 60;
    timerEl.textContent = `${m}:${s < 10 ? '0' : ''}${s}`;

    if (totalSeconds <= 0) {
      clearInterval(testTimerInterval);
      showToast("Время тестирования истекло! Автоматическая отправка ответов.");
      submitTestAnswers();
    }
  }, 1000);
}

function cancelTest() {
  clearInterval(testTimerInterval);
  resetTestStep();
}

async function submitTestAnswers() {
  clearInterval(testTimerInterval);
  const answers = {};
  activeTestQuestions.forEach(q => {
    const selected = document.querySelector(`input[name="q_${q.question_id}"]:checked`);
    if (selected) {
      answers[q.question_id] = parseInt(selected.value);
    }
  });

  try {
    const res = await apiRequest('/api/tests/evaluate', 'POST', {
      test_id: activeTestId,
      answers: answers
    });

    document.getElementById('testActiveStep').classList.add('d-none');
    document.getElementById('testResultStep').classList.remove('d-none');

    document.getElementById('resScoreText').textContent = `${res.score} из ${res.max_score}`;
    document.getElementById('resPercentText').textContent = `${res.percentage}%`;
    document.getElementById('resLevelText').textContent = res.level_name;

    const recContainer = document.getElementById('resRecommendedCourses');
    if (res.recommended_courses && res.recommended_courses.length > 0) {
      recContainer.innerHTML = res.recommended_courses.map(c => `
        <div class="col-md-6">
          <div class="card p-3 border shadow-sm rounded-3 h-100">
            <h6 class="fw-bold mb-1">${c.title}</h6>
            <p class="text-muted small mb-2">${c.description}</p>
            <div class="d-flex justify-content-between align-items-center mt-auto">
              <span class="fw-bold text-primary">${parseFloat(c.price_byn).toFixed(2)} BYN</span>
              <button class="btn btn-sm btn-primary" onclick="handleAddToCart(${c.course_id})">В корзину</button>
            </div>
          </div>
        </div>
      `).join('');
    } else {
      recContainer.innerHTML = `<div class="col-12 text-muted">Рекомендованных программ пока нет</div>`;
    }

    showToast("Результаты адаптивного тестирования успешно сохранены!");
  } catch (err) {
    showToast(err.message, true);
  }
}

// ==============================================================================
// 9. МОЁ ОБУЧЕНИЕ И ПРОГРЕСС МОДУЛЕЙ
// ==============================================================================
async function loadMyCourses() {
  if (!currentUser) return;
  try {
    const enrollments = await apiRequest('/api/learning/my-enrollments');
    const container = document.getElementById('enrolledCoursesList');

    if (!enrollments || enrollments.length === 0) {
      container.innerHTML = `
        <div class="col-12 text-center py-5">
          <i class="bi bi-mortarboard fs-1 text-muted"></i>
          <h5 class="mt-3 text-muted">Вы пока не зачислены ни на один курс</h5>
          <button class="btn btn-primary mt-2" onclick="navigate('catalog')">Перейти в каталог</button>
        </div>
      `;
      return;
    }

    container.innerHTML = enrollments.map(e => `
      <div class="col-md-6 col-lg-4">
        <div class="card h-100 shadow-sm rounded-4 p-4 border bg-white d-flex flex-column justify-content-between">
          <div>
            <div class="d-flex justify-content-between align-items-center mb-2">
              <span class="badge ${e.status === 'completed' ? 'bg-success' : 'bg-primary'}">${e.status === 'completed' ? 'Завершен' : 'В процессе'}</span>
              <span class="badge bg-light text-dark">${e.level_name}</span>
            </div>
            <h5 class="fw-bold mb-2">${e.course_title}</h5>
            <p class="text-muted small mb-3">${e.course_description || ''}</p>
          </div>

          <div>
            <div class="d-flex justify-content-between align-items-center small mb-1">
              <span>Прогресс: ${e.completed_modules} из ${e.modules_count} модулей</span>
              <span class="fw-bold">${e.progress_percent}%</span>
            </div>
            <div class="progress mb-3">
              <div class="progress-bar ${e.status === 'completed' ? 'bg-success' : 'bg-primary'}" style="width: ${e.progress_percent}%"></div>
            </div>

            <div class="d-flex gap-2">
              ${e.status !== 'completed' ? `
                <button class="btn btn-outline-primary btn-sm flex-grow-1" onclick="handleAdvanceModule(${e.course_id})">
                  <i class="bi bi-check2-circle me-1"></i> Изучить модуль
                </button>
              ` : `
                <a href="/api/reports/certificate/${e.course_id}" class="btn btn-success btn-sm flex-grow-1" download>
                  <i class="bi bi-file-earmark-pdf me-1"></i> Сертификат PDF
                </a>
              `}
            </div>
          </div>
        </div>
      </div>
    `).join('');
  } catch (err) {
    showToast(err.message, true);
  }
}

async function handleAdvanceModule(courseId) {
  try {
    const res = await apiRequest('/api/learning/advance', 'POST', { course_id: courseId });
    showToast(`Прогресс обновлен: ${res.completed_modules}/${res.modules_count} модулей (${res.progress_percent}%)`);
    loadMyCourses();
  } catch (err) {
    showToast(err.message, true);
  }
}

// ==============================================================================
// 10. ПАНЕЛЬ МЕНТОРА (CRUD КУРСОВ)
// ==============================================================================
let mentorCoursesCache = [];

function requestStatusBadge(status) {
  if (status === 'APPROVED') return '<span class="badge bg-success">Одобрена</span>';
  if (status === 'REJECTED') return '<span class="badge bg-danger">Отклонена</span>';
  return '<span class="badge bg-warning text-dark">На рассмотрении</span>';
}

function courseStatusBadge(status) {
  if (status === 'active') return '<span class="badge bg-success">Активен</span>';
  if (status === 'draft') return '<span class="badge bg-warning text-dark">Черновик</span>';
  return '<span class="badge bg-secondary">Архив</span>';
}

async function loadMentorCourses() {
  try {
    const courses = await apiRequest('/api/mentor/courses');
    mentorCoursesCache = courses;
    const tbody = document.getElementById('mentorCoursesTableBody');
    if (!courses.length) {
      tbody.innerHTML = '<tr><td colspan="8" class="text-center text-muted py-4">У вас пока нет курсов</td></tr>';
    } else {
      tbody.innerHTML = courses.map(c => `
        <tr>
          <td>${c.course_id}</td>
          <td class="fw-semibold">${esc(c.title)}</td>
          <td><span class="badge bg-light text-dark">${esc(c.competency_name)}</span></td>
          <td><span class="badge bg-primary bg-opacity-10 text-primary">${esc(c.level_name)}</span></td>
          <td>${Number(c.price_byn).toFixed(2)}</td>
          <td>${c.modules_count}</td>
          <td>${courseStatusBadge(c.status)}</td>
          <td class="text-nowrap">
            <button class="btn btn-outline-primary btn-sm" title="Запросить редактирование"
                    onclick="openCourseRequest(${c.course_id}, 'EDIT')">
              <i class="bi bi-pencil"></i>
            </button>
            <button class="btn btn-outline-danger btn-sm" title="Запросить удаление"
                    onclick="openCourseRequest(${c.course_id}, 'DELETE')">
              <i class="bi bi-trash"></i>
            </button>
          </td>
        </tr>
      `).join('');
    }
    await loadMentorRequests();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function loadMentorRequests() {
  try {
    const requests = await apiRequest('/api/mentor/course-requests');
    const tbody = document.getElementById('mentorRequestsTableBody');
    if (!tbody) return;
    if (!requests.length) {
      tbody.innerHTML = '<tr><td colspan="7" class="text-center text-muted py-3">Заявок пока нет</td></tr>';
      return;
    }
    tbody.innerHTML = requests.map(req => `
      <tr>
        <td>${req.request_id}</td>
        <td class="fw-semibold">${esc(req.course_title)}</td>
        <td>${req.request_type === 'EDIT' ? 'Редактирование' : 'Удаление'}</td>
        <td class="small">${esc(req.reason)}</td>
        <td>${requestStatusBadge(req.status)}</td>
        <td class="small text-muted">${esc(req.admin_comment || '—')}</td>
        <td class="small text-muted">${esc(String(req.created_at).slice(0, 19))}</td>
      </tr>
    `).join('');
  } catch (err) {
    showToast(err.message, true);
  }
}

function openCourseRequest(courseId, type) {
  const course = mentorCoursesCache.find(c => Number(c.course_id) === Number(courseId));
  if (!course) {
    showToast('Курс не найден в списке', true);
    return;
  }
  document.getElementById('reqCourseId').value = courseId;
  document.getElementById('reqCourseType').value = type;
  document.getElementById('reqCourseName').textContent = course.title;
  document.getElementById('courseRequestTitle').textContent =
    type === 'EDIT' ? 'Заявка на редактирование курса' : 'Заявка на удаление курса';
  document.getElementById('reqEditFields').classList.toggle('d-none', type !== 'EDIT');
  document.getElementById('reqCourseTitleInput').value = course.title || '';
  document.getElementById('reqCourseDescriptionInput').value = course.description || '';
  document.getElementById('reqCoursePriceInput').value = course.price_byn;
  document.getElementById('reqCourseStatusInput').value = course.status || 'active';
  document.getElementById('reqReasonInput').value = '';
  new bootstrap.Modal(document.getElementById('courseRequestModal')).show();
}

async function submitCourseRequest() {
  const courseId = Number(document.getElementById('reqCourseId').value);
  const type = document.getElementById('reqCourseType').value;
  const reason = document.getElementById('reqReasonInput').value.trim();
  if (reason.length < 5) {
    showToast('Укажите причину заявки (не менее 5 символов)', true);
    return;
  }

  const payload = { course_id: courseId, request_type: type, reason: reason };
  if (type === 'EDIT') {
    const proposed = {
      title: document.getElementById('reqCourseTitleInput').value.trim(),
      description: document.getElementById('reqCourseDescriptionInput').value.trim(),
      price_byn: Number(document.getElementById('reqCoursePriceInput').value),
      status: document.getElementById('reqCourseStatusInput').value
    };
    if (!proposed.title || proposed.title.length < 3) {
      showToast('Название курса должно содержать не менее 3 символов', true);
      return;
    }
    if (Number.isNaN(proposed.price_byn) || proposed.price_byn < 0) {
      showToast('Укажите корректную стоимость курса', true);
      return;
    }
    payload.proposed_data = proposed;
  }

  try {
    await apiRequest('/api/mentor/course-requests', 'POST', payload);
    bootstrap.Modal.getInstance(document.getElementById('courseRequestModal')).hide();
    showToast('Заявка отправлена администратору');
    await loadMentorRequests();
  } catch (err) {
    showToast(err.message, true);
  }
}

function openNewCourseModal() {
  const title = prompt("Введите название нового курса:");
  if (!title) return;
  const desc = prompt("Введите краткое описание курса:") || "";
  const price = prompt("Введите стоимость в BYN:", "150.00") || "150.00";

  apiRequest('/api/courses', 'POST', {
    title,
    description: desc,
    competency_id: 1,
    level_id: 2,
    price_byn: parseFloat(price),
    modules: [
      { title: "Модуль 1. Основы темы", description: "Теоретический раздел" },
      { title: "Модуль 2. Практическая работа", description: "Практические задания" }
    ]
  }).then(() => {
    showToast("Курс успешно создан!");
    loadMentorCourses();
  }).catch(err => showToast(err.message, true));
}

// ==============================================================================
// 11. ПАНЕЛЬ АДМИНИСТРАТОРА И АНАЛИТИЧЕСКИЙ ДАШБОРД
// ==============================================================================
async function loadAdminDashboard() {
  try {
    // 1. KPI Карточки
    const kpi = await apiRequest('/api/analytics/kpi');
    document.getElementById('kpiCardsContainer').innerHTML = `
      <div class="col-md-3">
        <div class="card p-3 border-0 shadow-sm rounded-4 text-center">
          <div class="text-muted small">Обучающихся</div>
          <div class="fs-2 fw-bold text-primary">${kpi.students_count}</div>
        </div>
      </div>
      <div class="col-md-3">
        <div class="card p-3 border-0 shadow-sm rounded-4 text-center">
          <div class="text-muted small">Активных курсов</div>
          <div class="fs-2 fw-bold text-success">${kpi.courses_count}</div>
        </div>
      </div>
      <div class="col-md-3">
        <div class="card p-3 border-0 shadow-sm rounded-4 text-center">
          <div class="text-muted small">Конверсия окончания</div>
          <div class="fs-2 fw-bold text-warning">${kpi.conversion_rate}%</div>
        </div>
      </div>
      <div class="col-md-3">
        <div class="card p-3 border-0 shadow-sm rounded-4 text-center">
          <div class="text-muted small">Общая выручка</div>
          <div class="fs-2 fw-bold text-danger">${kpi.total_revenue_byn.toFixed(2)} BYN</div>
        </div>
      </div>
    `;

    // 2. Графики Chart.js
    renderAdminCharts();

    // 3. Таблица пользователей
    loadAdminUsers();

    // 4. Пороги уровней
    loadAdminLevels();

    // 5. Валюты и скидки
    loadAdminFinance();

    // 6. Аудит
    loadAdminAudit();

    // 7. Справочник тестов для импорта
    loadImportTests();

    // 8. Управление курсами, заявки менторов и логи писем
    loadAdminCourses();
    loadAdminRequests();
    loadEmailLogs();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function renderAdminCharts() {
  const matrix = await apiRequest('/api/analytics/matrix');
  const popularity = await apiRequest('/api/analytics/popularity');

  // График компетенций (Bar)
  const compCtx = document.getElementById('competencyChart').getContext('2d');
  if (chartInstances['comp']) chartInstances['comp'].destroy();

  const labels = matrix.map(m => `${m.competency_name.slice(0, 15)}.. (${m.level_name})`);
  const scores = matrix.map(m => m.avg_score_percent);

  chartInstances['comp'] = new Chart(compCtx, {
    type: 'bar',
    data: {
      labels: labels,
      datasets: [{
        label: 'Средний балл %',
        data: scores,
        backgroundColor: '#3b82f6',
        borderRadius: 6
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: { y: { beginAtZero: true, max: 100 } }
    }
  });

  // График популярности (Doughnut)
  const popCtx = document.getElementById('popularityChart').getContext('2d');
  if (chartInstances['pop']) chartInstances['pop'].destroy();

  chartInstances['pop'] = new Chart(popCtx, {
    type: 'doughnut',
    data: {
      labels: popularity.slice(0, 5).map(p => p.title.slice(0, 20) + '..'),
      datasets: [{
        data: popularity.slice(0, 5).map(p => p.total_students || 1),
        backgroundColor: ['#1e3a8a', '#3b82f6', '#60a5fa', '#f59e0b', '#10b981']
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false
    }
  });
}

async function loadAdminUsers() {
  const search = (document.getElementById('adminUserSearch') || {}).value || '';
  const role = (document.getElementById('adminUserRoleFilter') || {}).value || '';
  const sort = (document.getElementById('adminUserSort') || {}).value || 'user_id';
  const qs = new URLSearchParams({ search: search, role: role, sort_by: sort });
  const users = await apiRequest('/api/users?' + qs.toString());
  document.getElementById('adminUsersTableBody').innerHTML = users.map(u => `
    <tr>
      <td>${u.user_id}</td>
      <td>${esc(u.email)}</td>
      <td class="fw-semibold">${esc(u.full_name)}</td>
      <td><span class="badge bg-secondary">${esc(u.role)}</span></td>
      <td><span class="badge bg-light text-dark text-uppercase">${esc(u.preferred_language)}</span></td>
      <td>
        <span class="badge ${u.is_active ? 'bg-success' : 'bg-danger'}">
          ${u.is_active ? 'Активен' : 'Заблокирован'}
        </span>
      </td>
      <td>
        <button class="btn btn-sm ${u.is_active ? 'btn-outline-danger' : 'btn-outline-success'}" onclick="handleToggleUserActive(${u.user_id})">
          ${u.is_active ? 'Блок' : 'Разблок'}
        </button>
      </td>
    </tr>
  `).join('');
}

async function handleToggleUserActive(userId) {
  try {
    await apiRequest('/api/users/toggle-active', 'POST', { user_id: userId });
    loadAdminUsers();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function loadAdminLevels() {
  const levels = await apiRequest('/api/levels');
  document.getElementById('adminLevelsTableBody').innerHTML = levels.map(l => `
    <tr>
      <td>${l.rank_no}</td>
      <td class="fw-bold">${l.name}</td>
      <td><input type="number" class="form-control form-control-sm w-75" id="lvl_min_${l.level_id}" value="${l.min_percent}"></td>
      <td><input type="number" class="form-control form-control-sm w-75" id="lvl_max_${l.level_id}" value="${l.max_percent}"></td>
      <td>
        <button class="btn btn-sm btn-primary" onclick="handleSaveLevel(${l.level_id})">
          <i class="bi bi-save"></i>
        </button>
      </td>
    </tr>
  `).join('');
}

async function handleSaveLevel(levelId) {
  const min_p = parseInt(document.getElementById(`lvl_min_${levelId}`).value);
  const max_p = parseInt(document.getElementById(`lvl_max_${levelId}`).value);
  try {
    await apiRequest(`/api/levels/${levelId}`, 'PUT', { min_percent: min_p, max_percent: max_p });
    showToast("Пороги уровня успешно обновлены!");
    loadAdminLevels();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function loadAdminFinance() {
  const currs = await apiRequest('/api/currencies');
  document.getElementById('adminCurrenciesTableBody').innerHTML = currs.map(c => `
    <tr>
      <td class="fw-bold">${c.currency_code}</td>
      <td><input type="number" step="0.0001" class="form-control form-control-sm" id="curr_rate_${c.currency_code}" value="${c.exchange_rate_to_byn}"></td>
      <td>
        <button class="btn btn-sm btn-outline-primary" onclick="handleSaveCurrency('${c.currency_code}')">
          <i class="bi bi-arrow-repeat"></i>
        </button>
      </td>
    </tr>
  `).join('');

  const discs = await apiRequest('/api/discounts');
  document.getElementById('adminDiscountsTableBody').innerHTML = discs.map(d => `
    <tr>
      <td class="fw-bold text-success">${d.promo_code}</td>
      <td>${d.discount_percent}%</td>
      <td class="small text-muted">${d.valid_from} — ${d.valid_to}</td>
    </tr>
  `).join('');
}

async function handleSaveCurrency(code) {
  const rate = parseFloat(document.getElementById(`curr_rate_${code}`).value);
  try {
    await apiRequest(`/api/currencies/${code}`, 'PUT', { rate });
    showToast(`Курс валюты ${code} обновлен!`);
  } catch (err) {
    showToast(err.message, true);
  }
}

function openNewDiscountModal() {
  const promo = prompt("Введите промокод (например ITAS30):");
  if (!promo) return;
  const percent = prompt("Размер скидки в % (от 1 до 100):", "30");
  if (!percent) return;

  apiRequest('/api/discounts', 'POST', {
    promo_code: promo,
    discount_percent: parseInt(percent),
    valid_from: '2026-01-01',
    valid_to: '2027-12-31'
  }).then(() => {
    showToast("Промокод успешно создан!");
    loadAdminFinance();
  }).catch(err => showToast(err.message, true));
}

async function loadAdminAudit() {
  const logs = await apiRequest('/api/analytics/audit-logs');
  document.getElementById('adminAuditTableBody').innerHTML = logs.map(l => `
    <tr>
      <td>${l.log_id}</td>
      <td class="text-muted">${esc(String(l.created_at).slice(0, 19))}</td>
      <td>${esc(l.email || 'Система')}</td>
      <td><span class="badge bg-light text-dark">${esc(l.action)}</span></td>
      <td class="font-monospace text-xs">${esc(typeof l.details === 'object' ? JSON.stringify(l.details) : (l.details || ''))}</td>
    </tr>
  `).join('');
}

async function loadImportTests() {
  const testSelect = document.getElementById('importTestSelect');
  testSelect.innerHTML = `
    <option value="1">Тест 1: Реляционные СУБД и SQL</option>
    <option value="2">Тест 2: Веб-технологии и архитектура</option>
    <option value="3">Тест 3: Алгоритмы и структуры данных</option>
  `;
}

async function submitImportQuestions() {
  const testId = document.getElementById('importTestSelect').value;
  const fmt = document.getElementById('importFormatSelect').value;
  const content = document.getElementById('importContentText').value;

  if (!content.trim()) {
    showToast("Введите текст для импорта", true);
    return;
  }

  try {
    const res = await apiRequest(`/api/import/questions/${testId}`, 'POST', {
      format: fmt,
      content: content
    });
    showToast(`Успешно импортировано ${res.imported_count} вопросов!`);
    document.getElementById('importContentText').value = '';
  } catch (err) {
    showToast(err.message, true);
  }
}

// ==============================================================================
// 11.1 АДМИН: УПРАВЛЕНИЕ КУРСАМИ
// ==============================================================================
let adminCoursesCache = [];

async function loadAdminCourses() {
  const tbody = document.getElementById('adminCoursesTableBody');
  if (!tbody) return;
  try {
    const search = (document.getElementById('adminCourseSearch') || {}).value || '';
    const status = (document.getElementById('adminCourseStatus') || {}).value || '';
    const qs = new URLSearchParams({ search: search, status: status });
    const courses = await apiRequest('/api/admin/courses?' + qs.toString());
    adminCoursesCache = courses;
    if (!courses.length) {
      tbody.innerHTML = '<tr><td colspan="7" class="text-center text-muted py-4">Курсы не найдены</td></tr>';
      return;
    }
    tbody.innerHTML = courses.map(c => `
      <tr>
        <td>${c.course_id}</td>
        <td class="fw-semibold">${esc(c.title)}</td>
        <td class="small">${esc(c.mentor_name)}</td>
        <td>${Number(c.price_byn).toFixed(2)}</td>
        <td>${c.modules_count}</td>
        <td>${courseStatusBadge(c.status)}</td>
        <td class="text-nowrap">
          <button class="btn btn-outline-primary btn-sm" onclick="openAdminCourseEdit(${c.course_id})">
            <i class="bi bi-pencil"></i> Изменить
          </button>
          <button class="btn btn-outline-danger btn-sm" onclick="handleAdminDeleteCourse(${c.course_id})">
            <i class="bi bi-trash"></i> Удалить
          </button>
        </td>
      </tr>
    `).join('');
  } catch (err) {
    showToast(err.message, true);
  }
}

function openAdminCourseEdit(courseId) {
  const course = adminCoursesCache.find(c => Number(c.course_id) === Number(courseId));
  if (!course) {
    showToast('Курс не найден', true);
    return;
  }
  document.getElementById('adminCourseId').value = course.course_id;
  document.getElementById('adminCourseTitleInput').value = course.title || '';
  document.getElementById('adminCourseDescriptionInput').value = course.description || '';
  document.getElementById('adminCoursePriceInput').value = course.price_byn;
  document.getElementById('adminCourseStatusInput').value = course.status || 'active';
  new bootstrap.Modal(document.getElementById('adminCourseModal')).show();
}

async function saveAdminCourse() {
  const courseId = Number(document.getElementById('adminCourseId').value);
  const title = document.getElementById('adminCourseTitleInput').value.trim();
  const description = document.getElementById('adminCourseDescriptionInput').value.trim();
  const price = Number(document.getElementById('adminCoursePriceInput').value);
  const status = document.getElementById('adminCourseStatusInput').value;
  if (title.length < 3) {
    showToast('Название курса должно содержать не менее 3 символов', true);
    return;
  }
  if (Number.isNaN(price) || price < 0) {
    showToast('Укажите корректную стоимость курса', true);
    return;
  }
  try {
    await apiRequest(`/api/courses/${courseId}`, 'PUT', {
      title: title, description: description, price_byn: price, status: status
    });
    bootstrap.Modal.getInstance(document.getElementById('adminCourseModal')).hide();
    showToast('Курс обновлён');
    await loadAdminCourses();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function handleAdminDeleteCourse(courseId) {
  if (!confirm('Удалить курс? Он будет скрыт из каталога, но история заказов и сертификаты сохранятся.')) return;
  try {
    await apiRequest(`/api/courses/${courseId}`, 'DELETE');
    showToast('Курс мягко удалён (архивирован)');
    await loadAdminCourses();
    if (document.getElementById('adminRequestsTableBody')) loadAdminRequests();
  } catch (err) {
    showToast(err.message, true);
  }
}

// ==============================================================================
// 11.2 АДМИН: ЗАЯВКИ МЕНТОРОВ
// ==============================================================================
function summarizeRequest(req) {
  if (req.request_type !== 'EDIT') return '<div class="text-muted">Удаление курса</div>';
  const data = req.proposed_data || {};
  const parts = [];
  if (data.title) parts.push('название: ' + esc(data.title));
  if (data.price_byn !== undefined && data.price_byn !== null) parts.push('цена: ' + esc(data.price_byn) + ' BYN');
  if (data.status) parts.push('статус: ' + esc(data.status));
  if (data.description) parts.push('описание изменено');
  return '<div class="text-muted">' + (parts.length ? parts.join('; ') : 'изменение полей') + '</div>';
}

async function loadAdminRequests() {
  const tbody = document.getElementById('adminRequestsTableBody');
  if (!tbody) return;
  try {
    const status = (document.getElementById('adminRequestStatus') || {}).value;
    const qs = new URLSearchParams(status ? { status: status } : {});
    const requests = await apiRequest('/api/admin/course-requests?' + qs.toString());
    if (!requests.length) {
      tbody.innerHTML = '<tr><td colspan="7" class="text-center text-muted py-4">Заявок нет</td></tr>';
      return;
    }
    tbody.innerHTML = requests.map(req => `
      <tr>
        <td>${req.request_id}</td>
        <td class="fw-semibold">${esc(req.course_title)}</td>
        <td class="small">${esc(req.mentor_name)}<br><span class="text-muted">${esc(req.mentor_email)}</span></td>
        <td>${req.request_type === 'EDIT' ? 'Редактирование' : 'Удаление'}</td>
        <td class="small">
          <div>${esc(req.reason)}</div>
          ${summarizeRequest(req)}
        </td>
        <td>
          ${requestStatusBadge(req.status)}
          ${req.admin_comment ? '<div class="small text-muted mt-1">' + esc(req.admin_comment) + '</div>' : ''}
        </td>
        <td class="text-nowrap">
          ${req.status === 'PENDING' ? `
            <button class="btn btn-success btn-sm" onclick="approveCourseRequest(${req.request_id})">
              <i class="bi bi-check2"></i> Одобрить
            </button>
            <button class="btn btn-outline-danger btn-sm" onclick="rejectCourseRequest(${req.request_id})">
              <i class="bi bi-x"></i> Отклонить
            </button>
          ` : '<span class="text-muted small">Обработана</span>'}
        </td>
      </tr>
    `).join('');
  } catch (err) {
    showToast(err.message, true);
  }
}

async function approveCourseRequest(requestId) {
  const comment = prompt('Комментарий администратора (необязательно):', '');
  if (comment === null) return;
  try {
    await apiRequest(`/api/admin/course-requests/${requestId}/approve`, 'POST', { comment: comment });
    showToast('Заявка одобрена, изменения применены');
    await loadAdminRequests();
    await loadAdminCourses();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function rejectCourseRequest(requestId) {
  const comment = prompt('Причина отклонения (обязательно):', '');
  if (comment === null) return;
  if (comment.trim().length < 3) {
    showToast('Укажите комментарий к отклонению', true);
    return;
  }
  try {
    await apiRequest(`/api/admin/course-requests/${requestId}/reject`, 'POST', { comment: comment.trim() });
    showToast('Заявка отклонена');
    await loadAdminRequests();
  } catch (err) {
    showToast(err.message, true);
  }
}

// ==============================================================================
// 11.3 АДМИН: ЛОГИ ПИСЕМ И ПРОВЕРКА SMTP
// ==============================================================================
async function loadEmailLogs() {
  const tbody = document.getElementById('adminEmailLogsTableBody');
  if (!tbody) return;
  try {
    const status = (document.getElementById('emailLogStatusFilter') || {}).value || '';
    const qs = new URLSearchParams({ limit: '200' });
    if (status) qs.set('status', status);
    const logs = await apiRequest('/api/admin/email-logs?' + qs.toString());

    try {
      const smtp = await apiRequest('/api/admin/smtp-status');
      const box = document.getElementById('smtpStatusBox');
      if (box) {
        if (smtp.configured) {
          let html = 'SMTP: <b>' + esc(smtp.host) + ':' + smtp.port + '</b> (' +
            esc(smtp.tls_mode_label || (smtp.use_tls ? 'STARTTLS' : 'SSL')) +
            ') · отправитель ' + esc(smtp.from);
          if (!smtp.password_set) {
            html += ' · <span class="text-danger">пароль не задан</span>';
          }
          if (smtp.warnings && smtp.warnings.length) {
            html += '<div class="text-danger mt-1">' +
              smtp.warnings.map(esc).join('<br>') + '</div>';
          }
          box.innerHTML = html;
        } else {
          box.innerHTML = '<span class="text-danger fw-semibold">SMTP не настроен.</span> ' +
            'Регистрация и восстановление пароля недоступны, пока не заполнены ' +
            'SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD и SMTP_FROM в файле .env.';
        }
      }
    } catch (e) { /* статус SMTP не критичен для отображения логов */ }

    if (!logs.length) {
      tbody.innerHTML = '<tr><td colspan="6" class="text-center text-muted py-4">Записей нет</td></tr>';
      return;
    }
    tbody.innerHTML = logs.map(log => `
      <tr>
        <td class="text-muted">${esc(String(log.created_at).slice(0, 19))}</td>
        <td>${esc(log.recipient)}</td>
        <td>${esc(log.subject)}</td>
        <td><span class="badge bg-light text-dark">${esc(log.email_type)}</span></td>
        <td>${log.status === 'SENT'
          ? '<span class="badge bg-success">SENT</span>'
          : '<span class="badge bg-danger">FAILED</span>'}</td>
        <td class="small" title="${esc(log.error_message || '')}">${esc((log.error_message || '').slice(0, 140))}</td>
      </tr>
    `).join('');
  } catch (err) {
    showToast(err.message, true);
  }
}

async function sendTestEmail() {
  const recipient = document.getElementById('testEmailRecipient').value.trim()
    || (currentUser ? currentUser.email : '');
  const subject = document.getElementById('testEmailSubject').value.trim();
  try {
    const res = await apiRequest('/api/admin/test-email', 'POST', {
      recipient: recipient, subject: subject
    });
    if (res.delivered) {
      showToast('Тестовое письмо доставлено на ' + recipient);
    } else {
      showToast('Письмо не доставлено: ' + (res.error || 'проверьте настройки SMTP'), true);
    }
    await loadEmailLogs();
  } catch (err) {
    showToast(err.message, true);
  }
}

function downloadGradesExcel() {
  window.location.href = '/api/reports/excel';
}

function downloadAnalyticalWord() {
  window.location.href = '/api/reports/word';
}


// ==============================================================================
// 12. ВЕРИФИКАЦИЯ E-MAIL, СБРОС ПАРОЛЯ И БОНУСЫ В КОРЗИНЕ
// ==============================================================================
let pendingVerifyEmail = '';

function showVerifyModal(email) {
  pendingVerifyEmail = email || '';
  document.getElementById('verifyEmailDisplay').textContent = pendingVerifyEmail || '—';
  document.getElementById('verifyCodeInput').value = '';
  const authInst = bootstrap.Modal.getInstance(document.getElementById('authModal'));
  if (authInst) authInst.hide();
  new bootstrap.Modal(document.getElementById('verifyModal')).show();
}

async function submitVerifyCode() {
  const code = document.getElementById('verifyCodeInput').value.trim();
  if (!/^[0-9]{6}$/.test(code)) {
    showToast('Введите 6-значный код из письма', true);
    return;
  }
  try {
    const res = await apiRequest('/api/auth/verify-email', 'POST', { email: pendingVerifyEmail, code: code });
    currentUser = res.user;
    bootstrap.Modal.getInstance(document.getElementById('verifyModal')).hide();
    updateUserUI();
    loadCartBadge();
    navigate('my-courses');
    showToast('E-mail подтверждён. Добро пожаловать!');
  } catch (err) {
    showToast(err.message, true);
  }
}

async function resendVerification() {
  try {
    const res = await apiRequest('/api/auth/resend-verification', 'POST', { email: pendingVerifyEmail });
    showToast(res.message || 'Код отправлен повторно на e-mail');
  } catch (err) {
    showToast(err.message, true);
  }
}

function showAuthFromVerify() {
  const inst = bootstrap.Modal.getInstance(document.getElementById('verifyModal'));
  if (inst) inst.hide();
  openAuthModal('login');
}

function openForgotModal(event) {
  if (event) event.preventDefault();
  const authInst = bootstrap.Modal.getInstance(document.getElementById('authModal'));
  if (authInst) authInst.hide();
  document.getElementById('resetEmailInput').value = document.getElementById('authEmailInput').value || '';
  document.getElementById('resetStep2').classList.add('d-none');
  new bootstrap.Modal(document.getElementById('resetModal')).show();
}

async function requestResetCode() {
  const email = document.getElementById('resetEmailInput').value.trim();
  if (!email) { showToast('Укажите e-mail', true); return; }
  try {
    const res = await apiRequest('/api/auth/forgot-password', 'POST', { email: email });
    document.getElementById('resetStep2').classList.remove('d-none');
    showToast(res.message || 'Код отправлен на e-mail');
  } catch (err) {
    showToast(err.message, true);
  }
}

async function submitResetPassword() {
  const email = document.getElementById('resetEmailInput').value.trim();
  const code = document.getElementById('resetCodeInput').value.trim();
  const newPassword = document.getElementById('resetPasswordInput').value;
  if (!/^[0-9]{6}$/.test(code)) { showToast('Введите 6-значный код', true); return; }
  if (newPassword.length < 8) { showToast('Пароль должен быть не короче 8 символов', true); return; }
  try {
    await apiRequest('/api/auth/reset-password', 'POST', { email: email, code: code, new_password: newPassword });
    bootstrap.Modal.getInstance(document.getElementById('resetModal')).hide();
    openAuthModal('login');
    document.getElementById('authEmailInput').value = email;
    showToast('Пароль изменён. Войдите с новым паролем.');
  } catch (err) {
    showToast(err.message, true);
  }
}

function syncCartBonusUI(cart) {
  const check = document.getElementById('useBonusCheck');
  const balanceEl = document.getElementById('cartBonusBalance');
  if (!check || !balanceEl) return;
  balanceEl.textContent = Number(cart.bonus_balance || 0).toFixed(2);
  const maxBonus = Number(cart.max_bonus_byn || 0);
  check.disabled = maxBonus <= 0;
  if (check.disabled) check.checked = false;
}

// --------------------------- ЛИЧНЫЙ КАБИНЕТ СТУДЕНТА ---------------------------
async function loadStudentCabinet() {
  if (!currentUser || currentUser.role !== 'STUDENT') return;
  try {
    const data = await apiRequest('/api/student/dashboard');
    const bonusEl = document.getElementById('bonusBalanceValue');
    if (bonusEl) bonusEl.textContent = Number(data.bonus_balance || 0).toFixed(2);
    renderHeatmap(data.heatmap || { days: [] });
    renderSkills(data.skills || []);
    renderOrders(data.orders || []);
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderHeatmap(heatmap) {
  const grid = document.getElementById('activityHeatmap');
  const summary = document.getElementById('heatmapSummary');
  if (!grid) return;
  const days = heatmap.days || [];
  if (!days.length) {
    grid.innerHTML = '<span class="small text-muted">Нет данных об активности</span>';
    return;
  }
  const cells = [];
  const first = new Date(days[0].day + 'T00:00:00');
  const offset = first.getDay();
  for (let i = 0; i < offset; i++) cells.push('<span class="hm-cell hm-empty"></span>');
  days.forEach(function(d) {
    let lvl = 0;
    if (d.actions > 0) lvl = 1;
    if (d.actions >= 2) lvl = 2;
    if (d.actions >= 4) lvl = 3;
    if (d.actions >= 7) lvl = 4;
    cells.push('<span class="hm-cell l' + lvl + '" title="' + d.day + ': ' + d.actions +
      ' действ., ' + d.points + ' баллов"></span>');
  });
  grid.innerHTML = cells.join('');
  if (summary) {
    summary.textContent = 'Активных дней: ' + (heatmap.active_days || 0) +
      ' · серия: ' + (heatmap.max_streak || 0) + ' · баллов: ' + (heatmap.total_points || 0);
  }
}

function renderSkills(skills) {
  const el = document.getElementById('skillsMatrix');
  if (!el) return;
  if (!skills.length) {
    el.innerHTML = '<div class="col-12 text-muted small">Пройдите входной тест, чтобы увидеть матрицу компетенций.</div>';
    return;
  }
  el.innerHTML = skills.map(function(s) {
    const pct = Math.max(0, Math.min(100, Number(s.best_percent || 0)));
    return '<div class="col-md-4"><div class="border rounded-3 p-3 h-100">' +
      '<div class="d-flex justify-content-between align-items-start gap-2">' +
      '<span class="fw-semibold small">' + s.name + '</span>' +
      '<span class="badge bg-primary bg-opacity-10 text-primary">' + s.level_name + '</span></div>' +
      '<div class="progress mt-2 skill-card-progress"><div class="progress-bar" style="width:' + pct + '%"></div></div>' +
      '<div class="small text-muted mt-2">Лучший результат: ' + pct + '% · попыток: ' + (s.attempts || 0) +
      ' · ранг: ' + (s.rank_among_competencies || '—') + '</div>' +
      '<div class="small text-muted">Завершено курсов: ' + (s.completed_courses || 0) + '</div>' +
      '</div></div>';
  }).join('');
}

function renderOrders(orders) {
  const el = document.getElementById('ordersHistory');
  if (!el) return;
  if (!orders.length) {
    el.innerHTML = '<div class="text-muted small py-2">Заказов пока нет.</div>';
    return;
  }
  el.innerHTML = orders.map(function(o) {
    const items = (o.items || []).map(function(it) {
      let extra = '';
      if (Number(it.discount_byn || 0) > 0) extra += ' · скидка ' + Number(it.discount_byn).toFixed(2);
      if (Number(it.bonus_byn || 0) > 0) extra += ' · бонусы ' + Number(it.bonus_byn).toFixed(2);
      return '<div class="order-item-line d-flex justify-content-between small">' +
        '<span>' + it.title + extra + '</span>' +
        '<span class="fw-semibold">' + Number(it.price_byn || 0).toFixed(2) + ' BYN</span></div>';
    }).join('');
    let meta = 'Скидка: ' + (o.discount_percent || 0) + '%';
    if (Number(o.bonus_used_byn || 0) > 0) meta += ' · списано бонусов: ' + Number(o.bonus_used_byn).toFixed(2);
    if (Number(o.bonus_earned_byn || 0) > 0) meta += ' · кэшбэк: +' + Number(o.bonus_earned_byn).toFixed(2);
    return '<div class="border rounded-3 p-3 mb-2">' +
      '<div class="d-flex justify-content-between align-items-center flex-wrap gap-2">' +
      '<div><b>Заказ №' + o.order_id + '</b> <span class="badge bg-light text-dark">' + (o.status || '') + '</span></div>' +
      '<div class="small text-muted">' + String(o.created_at || '').slice(0, 19) + ' · ' + o.currency_code + '</div></div>' +
      '<div class="small text-muted mt-1">' + meta + '</div>' +
      '<div class="mt-2">' + items + '</div>' +
      '<div class="text-end fw-bold mt-2">Итого: ' + Number(o.total_amount_byn || 0).toFixed(2) + ' BYN (' +
      Number(o.total_amount_original || 0).toFixed(2) + ' ' + o.currency_code + ')</div>' +
      '</div>';
  }).join('');
}

async function sendBroadcast() {
  const subject = document.getElementById('broadcastSubject').value.trim();
  const message = document.getElementById('broadcastMessage').value.trim();
  if (!subject || !message) {
    showToast('Заполните тему и текст рассылки', true);
    return;
  }
  try {
    const res = await apiRequest('/api/admin/broadcast', 'POST', { subject: subject, message: message });
    showToast('Рассылка: доставлено ' + res.sent + ', ошибок ' + (res.failed || 0) +
      ', всего ' + res.total + ' получателей');
    document.getElementById('broadcastSubject').value = '';
    document.getElementById('broadcastMessage').value = '';
  } catch (err) {
    showToast(err.message, true);
  }
}


