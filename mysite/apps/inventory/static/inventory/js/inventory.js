import InvHelpers from '/static/inventory/js/services/inventory_helpers.js';
import { InlineSearchWidget } from '/static/inventory/js/services/inline_search_widget.js';

// document.addEventListener('keydown', function(e) {
//     if (e.key === 'F2') {
//         e.preventDefault();
//         const form = document.getElementById('inventoryForm');
//         if (form) {
//             form.requestSubmit();
//         }
//     }
// });


// === Inventory Shortcuts - Alt+N/L/C/D + F2 Save ===
document.addEventListener('keydown', function(e) {

    // --- F2 = Save (your old code, keep it) ---
    if (e.key === 'F2') {
        e.preventDefault();
        const form = document.getElementById('inventoryForm');
        if (form) {
            form.requestSubmit();
        }
        return;
    }
    if (e.key === 'F3') {
        e.preventDefault();
        const btn = document.getElementById('viewListBtn');
        if (btn) btn.click();
        return;
    }

    // --- Alt + Key Shortcuts ---
    // Only work when Alt is pressed, no Ctrl, no Shift
    if (!e.altKey || e.ctrlKey || e.shiftKey || e.metaKey) {
        return;
    }

    const key = e.key.toLowerCase();

    // Alt + N = New - Reload / Clear form
    if (key === 'n') {
        e.preventDefault();
        window.location.reload();
        return;
    }

    // Alt + L = List - Click List button
    if (key === 'l') {
        e.preventDefault();
        const btn = document.getElementById('viewListBtn');
        if (btn) btn.click();
        return;
    }

    // Alt + C = Copy - Click Copy button
    if (key === 'c') {
        e.preventDefault();
        const btn = document.getElementById('copySameItemBtn');
        if (btn) btn.click();
        return;
    }

    // Alt + D = Delete - Click Delete button + Confirm
    if (key === 'd') {
        e.preventDefault();
        // Safety: Ask before delete, otherwise staff will delete by mistake
        if (confirm('Are you sure you want to delete this item?')) {
            const btn = document.getElementById('delete_inventory_item');
            if (btn) btn.click();
        }
        return;
    }
});


document.getElementById('delete_inventory_item').addEventListener('click', function(e) {
    e.preventDefault();
    InvHelpers.deleteInventoryItem();
    console.log('delete_inventory_item clicked')
});

document.getElementById('copySameItemBtn').addEventListener('click', function(e) {
    e.preventDefault();
    InvHelpers.copySameItem();
    console.log('copySameItemBtn clicked')
});

document.addEventListener('DOMContentLoaded', async function() {

    document.getElementById('id_prod_name').focus(); 
    IndexDBConfig.sync_indexdb('inventory', 'Inventory');

    const form = document.getElementById('inventoryForm');
    if (form) {
        form.addEventListener('submit', function(e) {
            e.preventDefault();
            InvHelpers.saveUpdateInventory();
        });
    }

    if(!window.companyConfigurations){
        // console.log('This si running')
        await window.loadCompanyConfigurations();
    }



    // Inline Quick Find widget — reuses GlobalSearchModal search engine
    window._iswInventory = new InlineSearchWidget({
        containerId: 'iswContainer',
        inputId: 'iswSearchInput',
        resultsId: 'iswResults',
        countId: 'iswCount',

        indexdbStore: 'inventory',
        primaryKey: 'inv_id',
        searchFields: ['prod_name', 'alias_name', 'barcode', 'manualbc', 'inv_id'],
        displayColumns: [
            { key: 'inv_id',    header: 'ID',   width: '50px' },

            // { key: 'prod_picture_thumb', header: 'Img', width: '40px', render: (val, item) => {
            //     if (val && window.companyConfigurations?.inventory?.pictures_allowed === true) return `<img src="/media/${val}" class="w-8 h-8 object-cover rounded shadow-sm border border-gray-200" style="min-width:32px;">`;
            //     else if (val == null && window.companyConfigurations?.inventory?.pictures_allowed === true) return `<img src="/static/no-image.webp" class="w-8 h-8 object-cover rounded shadow-sm border border-gray-200 opacity-50" style="min-width:32px;">`;
            //     else return '';
            // }},
            ...(window.companyConfigurations?.inventory?.pictures_allowed === true
            ? [{
                key: 'prod_picture_thumb',
                header: 'Img',
                width: '40px',
                render: (val, item) => {
                    if (val) {
                        return `<img src="/media/${val}" class="w-8 h-8 object-cover rounded shadow-sm border border-gray-200" style="min-width:32px;">`;
                    }

                    return `<img src="/static/no-image.webp" class="w-8 h-8 object-cover rounded shadow-sm border border-gray-200 opacity-50" style="min-width:32px;">`;
                }
            }]
            : []),
            { key: 'prod_name', header: 'Name' },
            { key: 'category_name',header: 'Category', width: '70px' },
            { key: 'brand_name',header: 'Brand', width: '70px' },
        ],
        excludeFilters: { active: false },
        pageSize: 23,
        sortBy: { key: 'inv_id', dir: 'desc' },   // newest items first

        onSelect: function (item) {
            InvHelpers.fetchAndFillInventoryData(item.inv_id);
        }
    });

    
    // console.log('This si running')
    if(window.companyConfigurations?.inventory?.pictures_allowed === true){
        // console.log('This si running')
        document.getElementById('image-section').classList.remove('hidden');
    } else {
        const identityCard = document.querySelector('.identity-card');
        identityCard.style.gridTemplateColumns = '1fr';
    }


    if(window.companyConfigurations?.inventory?.dzn_pack_name && window.companyConfigurations?.inventory?.dzn_pack_name != ''){
        // console.log('This si running')
        document.getElementById('dzn_pack_box').classList.remove('hidden');
        document.getElementById('dzn_pack_label').innerText = `${window.companyConfigurations?.inventory?.dzn_pack_name || 'Dozen'}`;
    }
    if(window.companyConfigurations?.inventory?.carton_pack_name && window.companyConfigurations?.inventory?.carton_pack_name != ''){
        // console.log('This si running')
        document.getElementById('carton_pack_box').classList.remove('hidden');
        document.getElementById('carton_pack_label').innerText = window.companyConfigurations?.inventory?.carton_pack_name || 'Carton';
    }
    // console.log(window.companyConfigurations?.inventory?.allow_stock_variation)
    // console.log(typeof(window.companyConfigurations?.inventory?.allow_stock_variation))

    const allowVariation =
    window.companyConfigurations?.inventory?.allow_stock_variation;

    const variationGroup = document.getElementById('variation-type-group');

    console.log('This is variation logic..',{
        allowVariation,
        type: typeof allowVariation,
        variationGroup
    });



    if (window.companyConfigurations?.inventory?.allow_stock_variation) {
        if (variationGroup) {
            variationGroup.classList.remove('hidden');
        }
    }




    //const form = document.getElementById('inventoryForm');

    if (!form) return;

    form.addEventListener('keydown', function (e) {

        if (e.key !== 'Enter') return;

        // Allow Enter inside textareas
        if (e.target.tagName === 'TEXTAREA') return;

        // Prevent form submission
        e.preventDefault();

        // Get all visible, enabled form fields
        const fields = Array.from(form.querySelectorAll(
            'input:not([type="hidden"]):not([type="button"]):not([type="submit"]):not([type="checkbox"]):not([type="file"]), select, textarea, button'
        )).filter(field =>
            !field.disabled &&
            field.offsetParent !== null &&
            field.type !== 'button'
        );

        const currentIndex = fields.indexOf(e.target);

        if (currentIndex !== -1) {

            // Move to next field
            const nextField = fields[currentIndex + 1];

            if (nextField) {
                nextField.focus();

                // Select text in input fields
                if (nextField.tagName === 'INPUT' &&
                    ['text', 'number', 'search'].includes(nextField.type)) {
                    nextField.select();
                }
            }
        }
    });


    




    





});
