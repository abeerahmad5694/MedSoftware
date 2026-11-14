from django.http import response
from apps.purchase.services.purchase_helpers import handle_inventory_valuation
from apps.inventory.services.valuation import _get_valuation_method
from apps.myglobal.services.helpers import get_user_perms
from logging import exception
from django.shortcuts import render
from django.db import transaction

# from django.db.models import Q
from django.views.decorators.http import require_GET, require_POST
# 
# from django.core.paginator import Paginator, EmptyPage
from django.views.decorators.csrf import csrf_exempt


from decimal import Decimal
import json
from apps.purchase.models import Purchase , PurchaseOrder
from apps.inventory.models import Inventory
from apps.myglobal.services.helpers import get_next_voucher
from django.http import JsonResponse
from apps.purchase.services.purchase_helpers import json_to_invoice, now_karachi
from apps.inventory.services.valuation import STOCK_IN, _reverse_voucher_stock
# from apps.sale.services.
from django.forms.models import model_to_dict
from apps.purchase.services.purchase_calculations import calculate_landed_cost
from apps.myledger.models import Vchno ,Gledg
from apps.myledger.services.dto import GledgLineDTO
from apps.myledger.services.voucher_utills import create_gledg_entries

DEFAULT_LABOUR_PAYABLE_ACCOUNT = 231000123
DEFAULT_FREIGHT_PAYABLE_ACCOUNT =231000124
DEFAULT_UNLOAD_PAYABLE_ACCOUNT = 231000125
DEFAULT_MY_CASH_ACCOUNT = 110000001
DEFAULT_MY_BANK_ACCOUNT = 111000001
DEFAULT_MY_CASH_CLIENT_ACCOUNT = 112000001



@csrf_exempt
@require_POST

def save_bill(request):
    user = request.user
    fields_will_update = {}
    system_fields = {}
    update=False
   
    valuation_method = _get_valuation_method(user.userprofile.company.id, user.userprofile.branch.id)
    has_edit_permission, edit_message = get_user_perms(request, "edit_purchase")
    has_return_permission, return_message = get_user_perms(request, "return_purchase")
   
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except:
        return JsonResponse({"success": False, "message": "Invalid JSON"}, status=400)

    if isinstance(payload, dict):
        payload = [payload]
    elif not isinstance(payload, list):
        return JsonResponse({"success": False, "message": "Invalid payload format"})


    # print('palyod=============',payload)
    # print('payment mode' ,payload[0]['header_payment_mode'])
    
    gledg_jobs = []
    synced_bills = []
    
    for data in payload:
        items = data.get("items", [])
        serial_items = data.get("serial_items", [])
        
        print('itemsssssssssssssssssss', items)
        
        if not items and not serial_items:
            return JsonResponse({"success": False, "message": "No items provided"})
        pur_type = data.get('header_pur_type',"p")
        is_return = False
        is_po = False
        table = Purchase

        if pur_type == "pr":
            is_return = True
        if pur_type == "po":
            is_po = True
            table = PurchaseOrder
        
        
        if is_return:
            if not has_return_permission:
                return JsonResponse({'success': False, 'message': return_message}, status=200)

        update = False
        bill_no_input = data.get('bill_no')
        if not bill_no_input:
            with transaction.atomic():
                # bill_no = get_next_voucher('PUR' if not is_po else 'PO')
                bill_no = get_next_voucher('PUR') # no need for seperate po number
        else:
            bill_no = int(bill_no_input)
            update = True

        try:
            with transaction.atomic():
                if update:
                    if not has_edit_permission:
                        transaction.set_rollback(True)
                        return JsonResponse({'success': False, 'message': edit_message}, status=200)
                    
                    old_bill = table.objects.filter(bill_no=bill_no, company=user.userprofile.company, branch=user.userprofile.branch)
                    if not old_bill:
                        transaction.set_rollback(True)
                        return JsonResponse({"success": False, "message": "Bill not found"})
                    
                    old_item = old_bill.filter(is_header=True).first()
                    fields_will_update = {
                        'dateent': old_item.dateent,
                        'date': old_item.date if not data.get('date') else data.get('date'),
                        'header_edit_count': old_item.header_edit_count + 1,
                        'user': old_item.user,
                        "bill_no": bill_no,
                    }
                    try:
                        if not valuation_method == 'LAST_PUR_PRICE':
                            for v_type in ('PURCHASE','PURCHASE_RETURN'):
                                _reverse_voucher_stock(
                                    company_id=user.userprofile.company.id,
                                    branch_id=user.userprofile.branch.id,
                                    voucher_type=v_type,
                                    voucher_bill_no=bill_no,
                                    block_if_partially_sold=True,
                                )
                        old_bill.delete()
                    except Exception as e:
                        transaction.set_rollback(True)
                        return JsonResponse({"success": False, "message": str(e)})
                else:
                    fields_will_update = {
                        'dateent': now_karachi(),
                        'date':now_karachi().date() if not data.get('date') else data.get('date'),
                        'header_edit_count': 0,
                        'user': user,
                        "bill_no": bill_no,
                    }   

                system_fields = {
                    "user": user,
                    "company": user.userprofile.company,
                    "branch": user.userprofile.branch,
                    "posterminal": user.userprofile.terminal,
                }
                
                if serial_items:
                    # 1. In-memory duplicate check in payload
                    serial_nos = [str(s.get('serial_no', '')).strip() for s in serial_items if s.get('serial_no')]
                    if len(serial_nos) != len(set(serial_nos)):
                        transaction.set_rollback(True)
                        return JsonResponse({'success': False, 'message': 'Duplicate serial numbers found in purchase items.'})

                    # 2. Check DB for active duplicates (bal_qty > 0)
                    existing_active_serials = list(Inventory.objects.filter(
                        company=user.userprofile.company,
                        serial_no__in=serial_nos,
                        bal_qty__gt=0
                    ).values_list('serial_no', flat=True))
                    if existing_active_serials:
                        transaction.set_rollback(True)
                        msg = 'Serial number already exists in stock with balance: ' + ', '.join(existing_active_serials)
                        return JsonResponse({'success': False, 'message': msg})

                    # 3. Bulk fetch parent products
                    parent_ids = {s['parent_inv_id'] for s in serial_items if s.get('parent_inv_id')}
                    parents_map = {
                        p.inv_id: p for p in Inventory.objects.filter(
                            inv_id__in=parent_ids,
                            company=user.userprofile.company
                        )
                    }

                    # 4. Prepare child Inventory rows
                    new_child_records = []
                    for s in serial_items:
                        p_id = s.get('parent_inv_id')
                        parent = parents_map.get(p_id)
                        if not parent:
                            transaction.set_rollback(True)
                            return JsonResponse({'success': False, 'message': f'Parent item {p_id} not found'})

                        cost_dec = Decimal(str(s.get('cost') or 0))
                        sn = str(s.get('serial_no', '')).strip()
                        
                        # parent('parent===========',parent)

                        child_inv = Inventory(
                            company=user.userprofile.company,
                            branch=user.userprofile.branch,
                            parent_item=parent,
                            is_variant=True,

                            # status=,
                            prod_name=f"{parent.prod_name} - {str( parent.processor or s.get('model_no') ).strip()}" if sn else f"{parent.prod_name} - {sn}",
                            prod_name_ur= parent.prod_name_ur,
                            # alias_name=parent.alias_name,
                            category=parent.category,
                            subcategory=parent.subcategory,
                            brand=parent.brand,
                            manufacturer=parent.manufacturer,
                            base_uom=parent.base_uom,
                            # base_price=parent.base_price,
                            # cost=cost_dec,
                            # last_pur_price=cost_dec,
                            
                            model_no = str( s.get('model_no') or '').strip() or None,
                            spax_detail = str( s.get('spax_detail') or '').strip() or None,
                            base_price = s.get('base_price') or 0,
                            
                            serial_no=sn,
                            serial_no2=str( s.get('serial_no2') or '').strip() or None,
                            color=str(s.get('color') or '').strip() or None,
                            processor=str(parent.processor or s.get('processor') or '').strip() or None,
                            ram=str(parent.ram or s.get('ram') or '').strip() or None,
                            storage=str(parent.storage or s.get('storage') or '').strip() or None,
                            condition= s.get('condition') or None,
                            model_year=str(s.get('model_year') or '').strip() or None,
                            warranty_end=s.get('warranty_end') or None,
                            user=user.username if hasattr(user, 'username') else str(user),
                            active=True,
                            is_deleted=False,
                        )
                        new_child_records.append((child_inv, s))

                    # 5. Bulk create child Inventory records
                    Inventory.objects.bulk_create([rec[0] for rec in new_child_records])

                    # 6. For each new child, append to items
                    for child_inv, s in new_child_records:
                        cost_dec = Decimal(str(s.get('cost') or 0))
                        items.append({
                            'inv_id': child_inv.inv_id,
                            'prod_name': child_inv.prod_name,
                            'product_name_ur': child_inv.prod_name_ur or "",
                            'qty': 1,
                            'rate': float(cost_dec),
                            'packing_mode': 1,
                            'pack_qty': 1,
                            'uom': child_inv.base_uom.name if child_inv.base_uom else None,
                            'row_discount_percent': 0,
                            'row_discount_amount': 0,
                            'row_net_total': float(cost_dec),
                            'row_batch_no': "",
                            'row_expiry_dt': str(child_inv.warranty_end) if child_inv.warranty_end else None,
                            'row_old_total_base_qty': 0,
                        })

                data.pop('serial_items', None)
                data.pop('local_id', None)
                data.pop('items', None)
                data.pop('date', None)
                data.pop('is_return', None)

                landed_calcs = calculate_landed_cost(items, data)

                invoices = []
                stock_rows = []
                return_amount = Decimal("0")
                positive_amount = Decimal("0")

                purchase_date = fields_will_update.get('date')

                for index, (item, landed) in enumerate(zip(items, landed_calcs)):
                    is_first = (index == 0)
                    row_net_total = Decimal(str(item.get("row_net_total") or "0"))
                    return_amount += abs(row_net_total) if row_net_total < 0 else Decimal("0")
                    positive_amount += row_net_total if row_net_total > 0 else Decimal("0")

                    if is_return and positive_amount > 0:
                        transaction.set_rollback(True)
                        return JsonResponse({"success": False, "message": f"Positive Qty not allowed {item.get('inv_id')}. For Return Switch To Purchase Return"})
                    elif not is_return and (return_amount > 0 or (Decimal(data.get('header_freight_amount') or 0) < 0) or (Decimal(data.get('header_labour_amount') or 0) < 0) or (Decimal(data.get('header_unload_amount') or 0) < 0)):
                        transaction.set_rollback(True)
                        return JsonResponse({"success": False, "message": f"Negative Qty not allowed {item.get('inv_id')}. For Return Switch To Purchase Return"})

                    invoices.append(json_to_invoice(
                        item=item,
                        header_fields=data if is_first else {},
                        fields_will_update=fields_will_update,
                        system_fields=system_fields,
                        is_header=is_first,
                        update=update,
                        landed_calc=landed
                    ))

                    inv_id = item.get('inv_id')
                    if inv_id:
                        # base_qty includes FOC packs; landed calc already computed this
                        base_qty = landed.get('base_qty', Decimal('0'))
                        if base_qty == 0:
                            # fallback for items without FOC (foc=0 path)
                            base_qty = Decimal(str(item.get('qty', 0))) * Decimal(str(item.get('pack_qty', 1)))
                        unit_cost_per_base = Decimal(str(landed.get('row_total_cost', 0) or 0))
                        expiry_date = item.get('row_expiry_dt') or None
                        batch_no = item.get('row_batch_no') or None
                        stock_rows.append((inv_id, base_qty, unit_cost_per_base, expiry_date, batch_no, index))

                table.objects.bulk_create(invoices)
                
                
                if not is_po:   # dont update stock if is po
                    if valuation_method == 'LAST_PUR_PRICE':
                        for (item, landed, (inv_id, base_qty, unit_cost, expiry, batch_no, row_idx)) in zip(items, landed_calcs, stock_rows):
                            if base_qty == 0:
                                continue
                            
                            old_base_qty = 0
                            if update:
                                old_base_qty = int(items[row_idx].get('row_old_total_base_qty') or 0)
                            
                            row_cost = landed.get('row_total_cost', 0) or 0

                            try:
                                handle_inventory_valuation(
                                    inv_id,
                                    base_qty,
                                    row_cost,
                                    called_from='PUR',
                                    old_base_qty=old_base_qty,
                                    update=update
                                )
                            except Exception as e:
                                print(f'[PUR LAST_PUR_PRICE] Error inv_id={inv_id}: {e}')
                    else:    
                        created_rows = list(table.objects.filter(bill_no=bill_no, company_id= user.userprofile.company, branch_id= user.userprofile.branch).order_by('id'))
                        for idx, (inv_id, base_qty, unit_cost, expiry, batch_no, _) in enumerate(stock_rows):
                            if base_qty == 0:
                                continue
                            try:
                                STOCK_IN(
                                    company_id=user.userprofile.company.id,
                                    branch_id=user.userprofile.branch.id,
                                    inventory_item_id=inv_id,
                                    base_quantity=base_qty,
                                    rate_cost_per_unit=unit_cost,
                                    voucher_date=purchase_date,
                                    voucher_type='PURCHASE_RETURN' if base_qty < 0 else 'PURCHASE',
                                    voucher_bill_no=bill_no,
                                    voucher_row_id=created_rows[idx].id,
                                    expiry_date=expiry,
                                    batch_no=batch_no,
                                    is_update=False,
                                )
                            except Exception as stock_err:
                                print(f'[STOCK_IN] Error for inv_id={inv_id}: {stock_err}')
                    
                synced_bills.append(bill_no)
                
                paid = Decimal(str(data.get('header_total_paid') or "0"))
                if paid != Decimal("0"):
                    gledg_jobs.append({
                        'data_copy': {
                            'header_total_paid': data.get('header_total_paid'),
                            'header_payment_mode': data.get('header_payment_mode'),
                            'header_acc_code': data.get('header_acc_code'),
                            'header_freight_amount': data.get('header_freight_amount'),
                            'header_freight_acc_code': data.get('header_freight_acc_code'),
                            'header_labour_amount': data.get('header_labour_amount'),
                            'header_labour_acc_code': data.get('header_labour_acc_code'),
                            'header_unload_amount': data.get('header_unload_amount'),
                            'header_unload_acc_code': data.get('header_unload_acc_code'),
                            'head': data.get('head'),
                        },
                        'bill_no': bill_no,
                        'dateent': fields_will_update.get('dateent'),
                        'update': update,
                        'is_return': is_return,
                        'is_po' : is_po
                    })
                else:
                    print(f"[PUR] paid=0, skip Gledg for bill {bill_no} - credit purchase")

        except Exception as e:
            import traceback
            traceback.print_exc()   # prints full traceback to server console
            return JsonResponse({"success": False, "message": str(e)})

            
    def process_gledg_jobs(jobs=gledg_jobs, request_mock=request):
        
        if not jobs:
            print("[GLEDG] No jobs, paid=0 case - skip")
            return
        
        
        for job in jobs:
            data = job['data_copy']
            bill_no = job['bill_no']
            update = job['update']
            dateent = job['dateent']
            is_return = job['is_return']
            is_po = job['is_po']
            gledg_description = 'PUR# '
            if is_po:
                gledg_description = 'Advance Given For PO# '            
            try:
                with transaction.atomic():
                    my_counter_account = DEFAULT_MY_CASH_ACCOUNT if not str(data.get('header_payment_mode')).startswith('111') else int(data.get('header_payment_mode'))
                    
                    v_type = 'CP' if not str(data.get('header_payment_mode')).startswith('111') else 'BP'
                    if is_return:
                        v_type = 'CR' if not str(data.get('header_payment_mode')).startswith('111') else 'BR'
                    
                    lines = [
                        GledgLineDTO(
                            accCode=int(data.get('header_acc_code') or 0),
                            head=data.get('head') or "",
                            notes= f"{gledg_description} {bill_no}" if not is_return else f"{gledg_description.replace('#', ' RETURN# ')} {bill_no}",
                            receiptNo = 0,
                            chqNo = '0',
                            amount = Decimal(abs(Decimal(data.get('header_total_paid') or 0))).quantize(Decimal("0.000")),
                            refAccCode = my_counter_account,
                            amtType = "DR" if not is_return else "CR",
                        ),
                    ]

                    if Decimal(str(data.get("header_freight_amount") or "0")) != Decimal("0"):
                        lines.append(
                            GledgLineDTO(
                                accCode=int(DEFAULT_FREIGHT_PAYABLE_ACCOUNT or 0) if not data.get('header_freight_acc_code') else int(data.get('header_freight_acc_code')),
                                head=data.get('head') or "",
                                notes= f"{gledg_description} {bill_no}",
                                receiptNo = 0,
                                chqNo = '0',
                                amount = Decimal(abs(Decimal(data.get('header_freight_amount')))).quantize(Decimal("0.000")),
                                refAccCode = my_counter_account,
                                amtType = "DR" if Decimal(data.get('header_freight_amount')) > 0 else 'CR',
                            ),
                        )

                    if Decimal(str(data.get("header_labour_amount") or "0")) != Decimal("0"):
                        lines.append(
                            GledgLineDTO(
                                accCode=int(DEFAULT_LABOUR_PAYABLE_ACCOUNT or 0) if not data.get('header_labour_acc_code') else int(data.get('header_labour_acc_code')),
                                head=data.get('head') or "",
                                notes= f"{gledg_description} {bill_no}",
                                receiptNo = 0,
                                chqNo = '0',
                                amount = Decimal(abs(Decimal(data.get('header_labour_amount')))).quantize(Decimal("0.000")),
                                refAccCode = my_counter_account,
                                amtType = "DR" if Decimal(data.get('header_labour_amount')) > 0 else 'CR',
                            ),
                        )

                    if Decimal(str(data.get("header_unload_amount") or "0")) != Decimal("0"):
                        lines.append(
                            GledgLineDTO(
                                accCode=int(DEFAULT_UNLOAD_PAYABLE_ACCOUNT or 0) if not data.get('header_unload_acc_code') else int(data.get('header_unload_acc_code')),
                                head=data.get('head') or "",
                                notes= f"{gledg_description} {bill_no}",
                                receiptNo = 0,
                                chqNo = '0',
                                amount = Decimal(abs(Decimal(data.get('header_unload_amount')))).quantize(Decimal("0.000")),
                                refAccCode = my_counter_account,
                                amtType = "DR" if Decimal(data.get('header_unload_amount')) > 0 else 'CR',
                            ),
                        )
                    
                    if update:
                        old_gledg = Gledg.objects.filter(PUR_INV='P',INVOICE_ID=bill_no).only('VNO').first()
                        if not old_gledg:
                            raise Exception("Purchase invoice does not exists in ledger")
                    
                    created, message, _vno = create_gledg_entries(
                        request = request_mock,
                        lines=lines,
                        date=dateent,
                        v_type=v_type,
                        remarks='',
                        pur_inv='P',
                        update=update,
                        vno_to_update = old_gledg.VNO if update and old_gledg else 0,
                        inv_id=bill_no,
                        called_by_invoices = True,
                    )
                    if not created:
                        raise Exception(f"Ledger creation failed: {message}")
            except Exception as e:
                print(f"Gledg creation error for {bill_no}: {e}")

    #transaction.on_commit(lambda: process_gledg_jobs())
    if gledg_jobs:
        transaction.on_commit(lambda: process_gledg_jobs())
        
        
    return JsonResponse({
        "success": True,
        "synced_bills": synced_bills,
        "bill_no": synced_bills[-1] if synced_bills else None
    })





def get_bill(request,bill_no):
    has_permission, message = get_user_perms(request, "edit_purchase")
    if not has_permission:
        return JsonResponse({'success': False, 'message': message}, status=200)

    user = request.user
    invoice_type = request.GET.get("invoice_type", "p")
    table = Purchase if invoice_type != "po" else PurchaseOrder
    bill_no = int(bill_no)
    vchno_type = "PUR" if invoice_type != "po" else "PO"
    if bill_no < 0:
        bill_no = Vchno.objects.filter(TYPE = vchno_type).first().VCHNO
        
    if not bill_no:
        return JsonResponse({"success": False, "message": "Invalid bill_no"})

    try:
        bill = table.objects.filter(bill_no=bill_no,company = user.userprofile.company,branch = user.userprofile.branch)
        # print('bill=============================',bill)
        if not bill:
            return JsonResponse({"success": False, "message": "Bill not found"})
    except Exception as e:
        return JsonResponse({"success": False, "message": str(e)})
    # header_row = bill.filter(is_header = True).first()
    # items = bill.filter(is_header = False)
    try:
        item_list = []
        for item in bill:
            if item.is_header:
                
                data_list = {
                "bill_no":item.bill_no,
                "branch":str(item.branch),
                "category":str(item.category),
                "company":str(item.company),
                "posterminal" :str(item.posterminal),
                "date":item.date,
                "dateedit":item.dateedit,
                "edit_by":item.edit_by,
                "header_bank_paid":item.header_bank_paid,
                "header_card_last4":item.header_card_last4,
                "header_cash_paid":item.header_cash_paid,
                "header_change_amount":item.header_change_amount,
                "header_delivery_charges":item.header_delivery_charges,
                "header_discount_amount":item.header_discount_amount,
                "header_discount_percent":item.header_discount_percent,
                "header_edit_count":item.header_edit_count,
                "header_gst_amount":item.header_gst_amount,
                "header_gst_percent":item.header_gst_percent,
                "header_item_total":item.header_item_total,
                "header_msc_charges":item.header_msc_charges,
                "header_net_total":item.header_net_total,
                "header_payment_mode":item.header_payment_mode,
                "header_remarks":item.header_remarks,
                'date':item.date.strftime('%m-%d-%Y') if item.date else None,
                'header_supl_inv_no':item.header_supl_inv_no,
                'header_supl_inv_date':item.header_supl_inv_date.strftime('%m-%d-%Y') if item.header_supl_inv_date else None,
                'header_our_ref':item.header_our_ref,
                'header_our_ref_date':item.header_our_ref_date.strftime('%m-%d-%Y') if item.header_our_ref_date else None,
                'header_delivery_person':item.header_delivery_person,
                'header_freight_amount':item.header_freight_amount,
                'header_labour_amount':item.header_labour_amount,
                'header_unload_amount':item.header_unload_amount,
                "header_total_items":item.header_total_items,
                "header_total_paid" :item.header_total_paid,
                "user" :str(item.user),
                "salesman" :item.salesman,
                "is_header":item.is_header,
                "header_acc_code":item.header_acc_code,
                "header_pur_type":item.header_pur_type,
            }
            item_qty = Decimal(str(item.qty or 0))
            item_foc = Decimal(str(item.foc_qty or 0))
            billed_qty = (item_qty + item_foc) if item_qty < 0 else (item_qty - item_foc)

            item_list.append({
                "inv_id": item.inv_id,
                "pack_qty": item.pack_qty,
                "packing_mode": item.packing_mode,
                "prod_name": item.prod_name,
                "qty": billed_qty,
                "foc_qty": item.foc_qty or 0,
                "paid_qty": billed_qty,
                "total_qty": item.qty or 0,
                "row_old_total_base_qty": (item.qty or 0) * (item.pack_qty or 1),
                "rate": item.rate,
                "row_discount_amount": item.row_discount_amount,
                "row_discount_percent": item.row_discount_percent,
                "row_net_total": item.row_net_total,
                "row_notes": item.row_notes,
                "uom": item.uom,
                'row_expiry_dt': item.row_expiry_dt.strftime('%Y-%m-%d') if item.row_expiry_dt else None,
                'row_batch_no': item.row_batch_no if item.row_batch_no else None,
                'tracking_type': getattr(item, 'tracking_type', None),
            })

        data_list['items']=item_list
        # print('data_list======================',item_list)
    except Exception as e:
        return JsonResponse({"success": False, "message": str(e)})
    # print('dtataa===================',data_list)
    return JsonResponse({"success": True,"data": data_list,"message":'Successfully Loaded!'})





