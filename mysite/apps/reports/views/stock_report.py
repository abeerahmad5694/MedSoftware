from django.shortcuts import render
from datetime import date
from django.db.models import Sum, DecimalField , F
from django.db.models.functions import Coalesce
from django.views.decorators.csrf import csrf_exempt
import json

from apps.myglobal.services.helpers import get_user_perms
from apps.purchase.models import Purchase
from apps.sale.models import Invoice
from apps.inventory.models import Inventory

@csrf_exempt
def stock_report(request):
    # Check permissions
    has_perm, _ = get_user_perms(request, 'view_stock_report')
    # Can optionally enforce this:
    # if not has_perm: return render(request, '403.html')
    
    has_cost_perm, _ = get_user_perms(request, 'see_cost_in_reports')
    
    date_from = request.POST.get('date_from') or request.GET.get('date_from') or date.today().isoformat()
    date_to = request.POST.get('date_to') or request.GET.get('date_to') or date.today().isoformat()
    
    # Purchases (O(n) db aggregation)
    purchases = Purchase.objects.filter(
         date__range=[date_from, date_to]
    ).values('inv_id').annotate(
        pur_qty=Coalesce(Sum(F('qty')*F('pack_qty')), 0.0, output_field=DecimalField()),
        pur_val=Coalesce(Sum('row_net_total'), 0.0, output_field=DecimalField())
    )
    pur_dict = {p['inv_id']: p for p in purchases if p['inv_id']}
    
    # Sales (O(n) db aggregation)
    sales = Invoice.objects.filter(
         date__range=[date_from, date_to]
    ).values('inv_id').annotate(
        sale_qty=Coalesce(Sum(F('qty')*F('pack_qty')), 0.0, output_field=DecimalField()),
        sale_val=Coalesce(Sum('row_net_total'), 0.0, output_field=DecimalField())
    )
    sale_dict = {s['inv_id']: s for s in sales if s['inv_id']}
    
    items = Inventory.objects.filter(is_deleted=False).select_related(
        'company', 'category', 'manufacturer', 'brand',
        'parent_item', 'parent_item__category', 'parent_item__manufacturer', 'parent_item__brand'
    )
    
    groups = {}
    
    for item in items:
        # Hide parent/master items where tracking_type = 'SERIAL' and is not a physical piece
        if item.tracking_type == 'SERIAL' and not item.is_variant:
            continue
            
        # Group items where model_no and parent_id are the same
        if item.parent_item_id:
            model_key = (item.model_no or '').strip().lower()
            group_key = f"p_{item.parent_item_id}_m_{model_key}"
        else:
            group_key = f"item_{item.inv_id}"
            
        pur = pur_dict.get(item.inv_id, {})
        sale = sale_dict.get(item.inv_id, {})
        
        pur_qty = float(pur.get('pur_qty') or 0)
        pur_val = float(pur.get('pur_val') or 0)
        sale_qty = float(sale.get('sale_qty') or 0)
        sale_val = float(sale.get('sale_val') or 0)
        bal_qty = float(item.bal_qty or 0)
        
        unit_cost = float(item.cost or item.last_pur_price or item.base_price or 0)
        
        if group_key not in groups:
            # 1. Manufacturer if not null else Brand
            mfg = item.manufacturer or (item.parent_item.manufacturer if item.parent_item else None)
            brd = item.brand or (item.parent_item.brand if item.parent_item else None)
            company_or_brand = mfg.name if mfg else (brd.name if brd else '')
            brand_name = brd.name if brd else ''
            
            cat = item.category or (item.parent_item.category if item.parent_item else None)
            category_name = cat.name if cat else ''
            
            # Display product name
            if item.parent_item and item.model_no and str(item.model_no).strip().lower() not in (item.prod_name or '').lower():
                display_name = f"{item.prod_name} ({item.model_no.strip()})"
            else:
                display_name = item.prod_name or (item.parent_item.prod_name if item.parent_item else '')
                
            groups[group_key] = {
                'inv_id': item.inv_id,
                'prod_name': display_name,
                'company': company_or_brand,
                'brand': brand_name,
                'category': category_name,
                'model_no': (item.model_no or '').strip(),
                'pur_qty': 0.0,
                'pur_val': 0.0,
                'sale_qty': 0.0,
                'sale_val': 0.0,
                'bal_qty': 0.0,
                'unit_cost': unit_cost,
                'cost_weight_sum': 0.0,
                'item_count': 0,
            }
            
        grp = groups[group_key]
        grp['pur_qty'] += pur_qty
        grp['pur_val'] += pur_val
        grp['sale_qty'] += sale_qty
        grp['sale_val'] += sale_val
        grp['bal_qty'] += bal_qty
        grp['item_count'] += 1
        if unit_cost > 0:
            grp['cost_weight_sum'] += unit_cost * (bal_qty if bal_qty > 0 else 1.0)
            grp['unit_cost'] = unit_cost
            
    data = []
    categories_set = set()
    brands_set = set()
    
    total_valuation = 0.0
    total_bal_qty = 0.0
    total_pur_qty = 0.0
    total_sale_qty = 0.0
    
    for grp in groups.values():
        pur_qty = grp['pur_qty']
        pur_val = grp['pur_val']
        sale_qty = grp['sale_qty']
        sale_val = grp['sale_val']
        bal_qty = grp['bal_qty']
        
        avg_pur_rate = round(pur_val / pur_qty, 2) if pur_qty > 0 else round(grp['unit_cost'], 2)
        avg_sale_rate = round(sale_val / sale_qty, 2) if sale_qty > 0 else 0.0
        
        # Valuation per row
        row_valuation = round(bal_qty * avg_pur_rate, 2) if avg_pur_rate > 0 else 0.0
        
        if not has_cost_perm:
            pur_qty = 0.0
            avg_pur_rate = 0.0
            row_valuation = 0.0
            
        if grp['category']:
            categories_set.add(grp['category'])
        if grp['company']:
            brands_set.add(grp['company'])
            
        total_bal_qty += bal_qty
        total_pur_qty += pur_qty
        total_sale_qty += sale_qty
        total_valuation += row_valuation
        
        data.append({
            'inv_id': grp['inv_id'],
            'prod_name': grp['prod_name'],
            'company': grp['company'],
            'brand': grp['brand'],
            'category': grp['category'],
            'model_no': grp['model_no'],
            'pur_qty': pur_qty,
            'avg_pur_rate': avg_pur_rate,
            'sale_qty': sale_qty,
            'avg_sale_rate': avg_sale_rate,
            'bal_qty': bal_qty,
            'valuation': row_valuation,
        })
        
    categories_list = sorted(list(categories_set))
    brands_list = sorted(list(brands_set))
        
    # Serialize for frontend filtering O(n) rendering
    data_json = json.dumps(data)

    context = {
        'date_from': date_from,
        'date_to': date_to,
        'data_json': data_json,
        'categories_list': categories_list,
        'brands_list': brands_list,
        'has_cost_perm': has_cost_perm,
        'total_valuation': round(total_valuation, 2),
        'total_bal_qty': total_bal_qty,
        'total_pur_qty': total_pur_qty,
        'total_sale_qty': total_sale_qty,
    }
    
    return render(request, 'reports/stock_report.html', context)
