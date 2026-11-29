const menuToggle = document.querySelector(".menu-toggle");
const navigation = document.querySelector("#primary-navigation");
const year = document.querySelector("#current-year");
const productCards = document.querySelectorAll(".product-card");
const filterButtons = document.querySelectorAll(".filter-button");
const basketList = document.querySelector(".basket-list");
const totalElement = document.querySelector("#basket-total");
const orderForm = document.querySelector("#order-form");
const statusMessage = document.querySelector("#form-status");
const deliveryDate = document.querySelector("#delivery-date");
const cartCounts = document.querySelectorAll(".cart-count");

const products = {
  gingerbread: { name: "Gingerbread keepsakes", price: 1200 },
  "yule-log": { name: "Chocolate yule log", price: 2800 },
  "gift-box": { name: "The little merry box", price: 2400 },
  "mince-pies": { name: "Winter mince pies", price: 1600 },
  "winter-cookies": { name: "Iced winter cookies", price: 1000 },
  "cinnamon-rolls": { name: "Christmas cinnamon rolls", price: 1400 },
};
const cart = new Map();
const money = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP", maximumFractionDigits: 0 });

if (menuToggle && navigation) {
  menuToggle.addEventListener("click", () => {
    const isOpen = menuToggle.getAttribute("aria-expanded") === "true";
    menuToggle.setAttribute("aria-expanded", String(!isOpen));
    navigation.classList.toggle("is-open", !isOpen);
  });

  navigation.addEventListener("click", (event) => {
    if (event.target.closest("a")) {
      menuToggle.setAttribute("aria-expanded", "false");
      navigation.classList.remove("is-open");
    }
  });
}

if (year) year.textContent = String(new Date().getFullYear());

filterButtons.forEach((button) => {
  button.addEventListener("click", () => {
    const filter = button.dataset.filter;
    filterButtons.forEach((filterButton) => {
      const selected = filterButton === button;
      filterButton.classList.toggle("is-active", selected);
      filterButton.setAttribute("aria-pressed", String(selected));
    });
    productCards.forEach((card) => {
      card.hidden = filter !== "all" && card.dataset.category !== filter;
    });
  });
});

function renderCart() {
  if (!basketList || !totalElement) return;
  basketList.replaceChildren();
  let itemCount = 0;
  let subtotal = 0;

  if (cart.size === 0) {
    const emptyMessage = document.createElement("li");
    emptyMessage.className = "basket-empty";
    emptyMessage.textContent = "Your basket is waiting for a little Christmas magic.";
    basketList.append(emptyMessage);
  }

  cart.forEach((quantity, id) => {
    const product = products[id];
    itemCount += quantity;
    subtotal += product.price * quantity;
    const item = document.createElement("li");
    item.className = "basket-item";
    const description = document.createElement("span");
    description.textContent = `${product.name} × ${quantity}`;
    const price = document.createElement("strong");
    price.textContent = money.format((product.price * quantity) / 100);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "remove-item";
    remove.dataset.remove = id;
    remove.setAttribute("aria-label", `Remove ${product.name} from basket`);
    remove.textContent = "Remove";
    item.append(description, price, remove);
    basketList.append(item);
  });

  cartCounts.forEach((count) => { count.textContent = String(itemCount); });
  totalElement.textContent = money.format(subtotal / 100);
}

document.querySelectorAll("[data-add]").forEach((button) => {
  button.addEventListener("click", () => {
    const id = button.dataset.add;
    cart.set(id, (cart.get(id) || 0) + 1);
    renderCart();
    statusMessage.textContent = `${products[id].name} added to your basket.`;
  });
});

if (basketList) {
  basketList.addEventListener("click", (event) => {
    const removeButton = event.target.closest("[data-remove]");
    if (!removeButton) return;
    cart.delete(removeButton.dataset.remove);
    renderCart();
  });
}

function setHolidayDateRange() {
  if (!deliveryDate) return;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  let year = today.getFullYear();
  const christmasEve = new Date(year, 11, 24);
  if (today >= christmasEve) year += 1;
  const start = new Date(year, 11, 1);
  const minDate = today >= start ? new Date(today.getTime() + 86400000) : start;
  const dateValue = (date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
  deliveryDate.min = dateValue(minDate);
  deliveryDate.max = dateValue(new Date(year, 11, 24));
}

setHolidayDateRange();
renderCart();

if (orderForm) {
  orderForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const formData = new FormData(orderForm);
    const hasCustomRequest = String(formData.get("custom-request") || "").trim().length > 0;
    if (cart.size === 0 && !hasCustomRequest) {
      statusMessage.textContent = "Add a treat to your basket or tell us about your custom bake request first.";
      return;
    }
    if (!deliveryDate.validity.valid) {
      deliveryDate.reportValidity();
      return;
    }
    const selectedDate = new Date(`${deliveryDate.value}T00:00:00`);
    if (selectedDate < new Date(`${deliveryDate.min}T00:00:00`) || selectedDate > new Date(`${deliveryDate.max}T00:00:00`)) {
      statusMessage.textContent = "Choose a date in the available Christmas window.";
      return;
    }
    const items = Array.from(cart, ([id, quantity]) => `${products[id].name} × ${quantity}`);
    const customRequest = String(formData.get("custom-request") || "").trim();
    const requestDetails = [
      `Order request for ${formData.get("name")}`,
      `Email: ${formData.get("email")}`,
      `Preferred date: ${selectedDate.toLocaleDateString("en-GB")}`,
      ...(items.length ? [`Items: ${items.join(", ")}`, `Subtotal: ${money.format(Array.from(cart).reduce((sum, [id, quantity]) => sum + products[id].price * quantity, 0) / 100)}`] : []),
      ...(customRequest ? [`Custom request: ${customRequest}`] : []),
      "No order has been sent and no payment has been taken. Copy this draft and contact the bakery to confirm.",
    ];
    statusMessage.textContent = requestDetails.join("\n");
  });
}
