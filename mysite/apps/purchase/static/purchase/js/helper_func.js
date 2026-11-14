import {
  updateLocalCartItem,
  findCartIndexById,
  getCart,
  removeFromLocalCart,
  deleteCartItem,
  clearCart,
  renderCart,
  selectedRow,
  bindCartEvents,
  handleCartUpdate,
  selectLastRow,
  refreshCartUI,
} from "./cart.js";

// import { features, get_features } from "./waste/pos_features.js";
import {
  fetchBill,
  // buildReceiptData,
  calculateTotals,
  // call_Receipt_func
} from "./bill_crud.js";

import {
  paymentMode,
  cardDetails,
  cardNumber,
  searchInput,
  deliveryCharges,
  old_inv_search,
  load_bill,
  discountInput,
  receivedAmount,
  lastBillAmount,
  cashAmount,
  bankAmount,
  receivedAmountLabel,
  changeAmountLabel,
  zoomInBtn,
  zoomOutBtn,
  getAllCartRows,
  btnNewBill,
  btnSaveBill,
  btnConvertToWholesale,
  searchAccountBtn,
  multiline,
  directPrinting,
  barcodeScanCheckbox,
  purchaseRadio,
  purchaseReturnRadio,
} from "./dom_elements.js";

let is_discount_per_item = true;

// _______________________ Zoom Controller ________________
let zoom = 1;
const body = document.body;
if (zoomInBtn) {
  zoomInBtn.addEventListener("click", () => {
    body.style.zoom = zoom += 0.1;
  });
}

if (zoomOutBtn) {
  zoomOutBtn.addEventListener("click", () => {
    body.style.zoom = zoom = Math.max(0.5, zoom - 0.1);
  });
}

// _______________________ Key Events Control ____________________
document.addEventListener("keydown", function (e) {
  const triggerShortcut = (action) => {
    e.preventDefault();
    e.stopPropagation();
    e.stopImmediatePropagation();
    if (typeof action === "function") action();
  };

  if (e.ctrlKey && e.key.toLowerCase() === "d") {
    return triggerShortcut(() => {
      if (deliveryCharges) deliveryCharges.focus();
    });
  }

  if (e.ctrlKey && e.key.toLowerCase() === "i") {
    return triggerShortcut(() => {
      if (old_inv_search) {
        old_inv_search.scrollIntoView({ behavior: "smooth", block: "center" });
        old_inv_search.focus();
      }
    });
  }

  if (e.ctrlKey && e.key.toLowerCase() === "l") {
    return triggerShortcut(() => {
      if (load_bill) {
        load_bill.scrollIntoView({ behavior: "smooth", block: "center" });
        load_bill.focus();
      }
    });
  }

  if (e.altKey && e.key.toLowerCase() === "n") {
    return triggerShortcut(() => {
      if (btnNewBill) btnNewBill.click();
    });
  }

  if (e.ctrlKey && e.key.toLowerCase() === "q") {
    return triggerShortcut(() => {
      if (btnConvertToBill) btnConvertToBill.click();
    });
  }
  if (e.ctrlKey && e.key.toLowerCase() === "s") {
    return triggerShortcut(() => {
      if (btnSaveBill) btnSaveBill.click();
    });
  }
  if (e.altKey && e.key.toLowerCase() === "w") {
    return triggerShortcut(() => {
      if (btnConvertToWholesale) btnConvertToWholesale.click();
    });
  }
  if (e.altKey && e.key.toLowerCase() === "s") {
    return triggerShortcut(() => {
      if (searchAccountBtn) searchAccountBtn.click();
    });
  }
  if (e.altKey && e.key.toLowerCase() === "m") {
    return triggerShortcut(() => {
      if (multiline) multiline.click();
    });
  }
  if (e.altKey && e.key.toLowerCase() === "r") {
    return triggerShortcut(() => {
      if (purchaseReturnRadio) purchaseReturnRadio.click();
    });
  }
  if (e.altKey && e.key.toLowerCase() === "p") {
    return triggerShortcut(() => {
      if (purchaseRadio) purchaseRadio.click();
    });
  }
  if (e.altKey && e.key.toLowerCase() === "d") {
    return triggerShortcut(() => {
      if (directPrinting) directPrinting.click();
    });
  }
  if (e.altKey && e.key.toLowerCase() === "b") {
    return triggerShortcut(() => {
      if (barcodeScanCheckbox) barcodeScanCheckbox.click();
    });
  } else if (e.altKey) {
    let modeValue = null;

    switch (e.key.toLowerCase()) {
      case "1":
      case "b":
        modeValue = "base";
        break;
      case "2":
      case "w":
        modeValue = "wholesale";
        break;
      case "3":
      case "c":
        modeValue = "carton";
        break;
      case "4":
      case "d":
        modeValue = "dzn";
        break;
    }

    if (modeValue) {
      return triggerShortcut(() => {
        // Find matching radio input by value
        const targetRadio = document.querySelector(
          `input[name="price_mode"][value="${modeValue}"]`,
        );

        if (targetRadio && !targetRadio.checked) {
          targetRadio.checked = true;
          // This fires your existing priceModeRadios event listener
          targetRadio.dispatchEvent(new Event("change", { bubbles: true }));
        }
      });
    }
  }

  // Escape to search
  if (e.key === "Escape") {
    return triggerShortcut(() => {
      if (searchInput) {
        searchInput.focus();
        searchInput.value = "";
      }
    });
  }

  // Row navigation keys
  const rows = getAllCartRows();
  if (rows.length === 0) return;

  let currentIndex = Array.from(rows).findIndex((r) =>
    r.classList.contains("selected-row"),
  );

  if (document.activeElement === searchInput) {
    console.log("iam here ");
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();

      if (currentIndex !== -1) {
        rows[currentIndex].classList.remove("selected-row");
      }

      if (e.key === "ArrowDown") {
        currentIndex = (currentIndex + 1) % rows.length;
      } else if (e.key === "ArrowUp") {
        currentIndex = (currentIndex - 1 + rows.length) % rows.length;
      }

      rows[currentIndex].classList.add("selected-row");
      rows[currentIndex].scrollIntoView({
        behavior: "smooth",
        block: "nearest",
      });
    }
  }

  if (e.key == "`") {
    e.preventDefault();

    const selectedRow = document.querySelector(".cart-item-row.selected-row");

    if (!selectedRow) return;

    const qtyInput = selectedRow.querySelector(".qty-input");

    if (qtyInput) {
      qtyInput.focus();
      qtyInput.select(); // optional: selects existing quantity
    }
  }

  // _______________________ Cart Arrow Navigation (VFP Style) _______________________

  const activeElement = document.activeElement;
  const activeCartRow = activeElement?.closest(".cart-item-row");

  if (
    activeCartRow &&
    ["ArrowDown", "ArrowUp", "ArrowRight", "ArrowLeft"].includes(e.key)
  ) {
    const rowList = Array.from(rows);
    const rowIndex = rowList.indexOf(activeCartRow);

    if (rowIndex !== -1) {
      if (activeElement.tagName === "INPUT" && activeElement.type === "number") {
        try {
          activeElement.type = "text";
          activeElement.inputMode = "decimal";
        } catch (err) {}
      }

      const isSelect = activeElement.tagName === "SELECT";

      const getRowInputs = (row) =>
        Array.from(
          row.querySelectorAll(
            "input:not([type='hidden']):not([readonly]):not(:disabled), select:not(:disabled), textarea:not(:disabled)",
          ),
        ).filter((el) => el.getClientRects().length > 0);

      const moveToField = (field) => {
        if (!field) return;

        rowList.forEach((row) => row.classList.remove("selected-row"));
        field.closest(".cart-item-row")?.classList.add("selected-row");

        field.focus();

        if (
          field.tagName === "INPUT" &&
          ![
            "checkbox",
            "radio",
            "button",
            "hidden",
            "submit",
            "reset",
          ].includes(field.type)
        ) {
          field.select?.();
        }

        field.closest(".cart-item-row")?.scrollIntoView({
          behavior: "smooth",
          block: "nearest",
        });
      };

      // _______________________ Left / Right: Same Row _______________________
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        const rowInputs = getRowInputs(activeCartRow);
        const currentIndex = rowInputs.indexOf(activeElement);

        if (currentIndex !== -1) {
          let canMove = false;

          if (isSelect) {
            canMove = true;
          } else {
            const value = activeElement.value ?? "";
            const start = activeElement.selectionStart;
            const end = activeElement.selectionEnd;

            const hasSelection =
              typeof start === "number" &&
              typeof end === "number" &&
              start !== end;

            if (!hasSelection) {
              if (e.key === "ArrowLeft") {
                canMove = start === 0 || typeof start !== "number";
              } else if (e.key === "ArrowRight") {
                canMove = end === value.length || typeof end !== "number";
              }
            }
          }

          if (canMove) {
            const targetIndex =
              e.key === "ArrowRight" ? currentIndex + 1 : currentIndex - 1;

            if (targetIndex >= 0 && targetIndex < rowInputs.length) {
              e.preventDefault();
              moveToField(rowInputs[targetIndex]);
            }
          }
        }
      }

      // _______________________ Up / Down: Between Rows _______________________
      if (e.key === "ArrowUp" || e.key === "ArrowDown") {
        const targetRowIndex =
          e.key === "ArrowDown" ? rowIndex + 1 : rowIndex - 1;

        if (targetRowIndex >= 0 && targetRowIndex < rowList.length) {
          const targetRow = rowList[targetRowIndex];
          const currentCell = activeElement.closest("td");
          const cellIndex = currentCell ? currentCell.cellIndex : -1;

          let targetInput =
            cellIndex !== -1
              ? targetRow.cells[cellIndex]?.querySelector(
                  "input:not([type='hidden']):not([readonly]):not(:disabled), select:not(:disabled), textarea:not(:disabled)",
                )
              : null;

          if (!targetInput) {
            const currentInputs = getRowInputs(activeCartRow);
            const currentIdx = currentInputs.indexOf(activeElement);
            const targetInputs = getRowInputs(targetRow);
            targetInput = targetInputs[currentIdx] || targetInputs[0];
          }

          // Fallback into nested serial table if target row is a serial parent
          if (!targetInput && targetRow.classList.contains("serial-parent-row")) {
            const parentId = targetRow.dataset.rowId;
            const nestedRow = document.querySelector(`.serial-nested-row[data-parent-row-id="${parentId}"]`);
            if (nestedRow) {
              const serialInputs = Array.from(nestedRow.querySelectorAll(".serial-child-input")).filter(el => !el.disabled);
              targetInput = e.key === "ArrowUp" ? serialInputs[serialInputs.length - 1] : serialInputs[0];
            }
          }

          if (targetInput) {
            e.preventDefault();
            moveToField(targetInput);
          }
        }
      }
    }
  }

  // _______________________ Cart TAB Navigation _______________________
  if (e.key === "Tab" && !e.shiftKey) {
    const activeElement = document.activeElement;

    // Check if currently focused element is a cart delete button
    if (activeElement?.classList.contains("remove-item-btn")) {
      const currentRow = activeElement.closest(".cart-item-row");

      if (!currentRow) return;

      const rows = Array.from(getAllCartRows());
      const currentIndex = rows.indexOf(currentRow);

      if (currentIndex === -1) return;

      e.preventDefault();
      e.stopPropagation();
      e.stopImmediatePropagation();

      // ------------------------------------------------
      // If this is NOT the last row:
      // Go to next row's Qty
      // ------------------------------------------------
      if (currentIndex < rows.length - 1) {
        const nextRow = rows[currentIndex + 1];
        const nextQty = nextRow.querySelector(".qty-input");

        if (nextQty) {
          // Update selected row
          rows.forEach((row) => row.classList.remove("selected-row"));
          nextRow.classList.add("selected-row");

          nextQty.focus();
          nextQty.select();
        }

        return;
      }

      // ------------------------------------------------
      // If this IS the last row:
      // Go to Search
      // ------------------------------------------------
      if (searchInput) {
        searchInput.focus();
        searchInput.select?.();
      }
      return;
    }
  }
});

if (lastBillAmount) {
  lastBillAmount.addEventListener("click", () => {
    fetchBill();
  });
}

// _______________________ Get CSRF Cookie _____________________________
function getCookie(name) {
  let cookieValue = null;
  if (document.cookie && document.cookie !== "") {
    const cookies = document.cookie.split(";");
    for (let cookie of cookies) {
      cookie = cookie.trim();
      if (cookie.startsWith(name + "=")) {
        cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
        break;
      }
    }
  }
  return cookieValue;
}

// ________________________ Payment Mode UI Box Listener _____________________
export function handlePaymentModeChange() {
  // if (paymentMode.value === "card") {
  //   if (receivedAmountLabel) receivedAmountLabel.textContent = "Received Card Amount (+)";
  //   if (changeAmountLabel) changeAmountLabel.textContent = 'Change Amount';
  //   if (cardDetails) cardDetails.style.display = "block";
  //   if (cardNumber) cardNumber.focus();
  // }

  if (
    paymentMode.value != window.getDefaultAccount("default_cash_acc", 110000001)
  ) {
    if (receivedAmountLabel)
      receivedAmountLabel.textContent = "Paid Bank Amount (+)";
    if (receivedAmountLabel) receivedAmountLabel.style.color = "#d56262";
    // if (changeAmountLabel) changeAmountLabel.textContent = 'Taken as Bank Amount';
    // if (cardDetails) cardDetails.style.display = "block";
  } else {
    if (receivedAmountLabel)
      receivedAmountLabel.textContent = "Paid Cash Amount (+)";
    if (changeAmountLabel) changeAmountLabel.textContent = "Change Amount";
    if (cardDetails) cardDetails.style.display = "none";
    if (cardNumber) cardNumber.value = "";
  }
}

if (paymentMode) {
  paymentMode.addEventListener("change", handlePaymentModeChange);
}

// ___________________ Toast Alerts ___________________
function showToast(msg, type = "info") {
  const toast = document.createElement("div");
  toast.textContent = msg;
  toast.style.position = "fixed";
  toast.style.bottom = "20px";
  toast.style.right = "20px";
  toast.style.padding = "10px 16px";
  toast.style.background =
    type === "success" ? "#4CAF50" : type === "error" ? "#f44336" : "#2196F3";
  toast.style.color = "#fff";
  toast.style.borderRadius = "6px";
  toast.style.boxShadow = "0 2px 6px rgba(0,0,0,0.2)";
  toast.style.zIndex = "9999";
  toast.style.opacity = "0";
  toast.style.transition = "opacity 0.3s ease";
  document.body.appendChild(toast);
  setTimeout(() => (toast.style.opacity = "1"), 50);
  setTimeout(() => {
    toast.style.opacity = "0";
    setTimeout(() => toast.remove(), 500);
  }, 3000);
}

function resetUI() {
  if (discountInput) discountInput.value = 0;
  if (deliveryCharges) deliveryCharges.value = 0;
  if (receivedAmount) receivedAmount.value = 0;

  clearCart();
  renderCart();
  refreshCartUI();

  if (cardDetails) cardDetails.style.display = "none";
  if (cardNumber) cardNumber.value = "";
  if (paymentMode) paymentMode.value = "cash";
}

export {
  renderCart,
  selectedRow,
  getCookie,
  bindCartEvents,
  handleCartUpdate,
  selectLastRow,
  refreshCartUI,
  fetchBill,
  // buildReceiptData,
  showToast,
  resetUI,
  calculateTotals,
  // call_Receipt_func,
};
