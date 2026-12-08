"""Curated vendor help questions and answers for the GEM chat assistant."""

from core.chat_faq_matching import ChatFAQ as VendorFAQ
from core.chat_faq_matching import answer_faq


VENDOR_FAQS = (
    VendorFAQ(
        'Where do I open my Vendor Dashboard?',
        ('open vendor dashboard', 'vendor dashboard link', 'manage my shop dashboard'),
        'Open your [Vendor Dashboard](/vendor/). It links to your products, orders, '
        'customers, payments, delivery settings, and shop setup.',
    ),
    VendorFAQ(
        'How do I register as a vendor?',
        ('register as a vendor', 'become a vendor', 'start selling on olid stores'),
        'Sign in or create an account, choose the option to sell, and complete the shop '
        'application at [Vendor application](/vendor/application/).',
    ),
    VendorFAQ(
        'Where can I continue my shop application?',
        ('continue my shop application', 'open my vendor application'),
        'Continue the application at [Vendor application](/vendor/application/). '
        'Complete the requested shop details and follow the status shown there.',
    ),
    VendorFAQ(
        'What does it mean if my shop is still a draft?',
        ('shop still a draft', 'draft shop meaning'),
        'A draft has not yet been submitted for review. Complete the required shop and '
        'payout information, then submit it from [your application](/vendor/application/).',
    ),
    VendorFAQ(
        'What does submitted for review mean?',
        ('submitted for review meaning', 'shop is awaiting review'),
        'Your application has been sent to the platform team. Check its current status at '
        '[Vendor application](/vendor/application/); you can update details there if the '
        'page allows it.',
    ),
    VendorFAQ(
        'What should I do after my shop is approved?',
        ('after my shop is approved', 'shop approval next steps'),
        'Check the shop status in your [Vendor Dashboard](/vendor/), confirm your products '
        'and delivery settings, and use the visibility controls when you are ready for '
        'customers to find the shop.',
    ),
    VendorFAQ(
        'Where do I set up my payout and bank details?',
        ('set up my payout', 'bank details for payouts', 'payout bank setup'),
        'Open [Payout setup](/vendor/payout/) to review or enter the bank and account '
        'details requested for your shop.',
    ),
    VendorFAQ(
        'How do I change the bank account used for payouts?',
        ('change bank account for payouts', 'update payout bank account'),
        'Review and update your details on [Payout setup](/vendor/payout/). Follow any '
        'verification or submission steps shown there; do not send bank details in chat.',
    ),
    VendorFAQ(
        'How can I check whether payout setup is complete?',
        ('check payout setup complete', 'payout setup status'),
        'Open [Payout setup](/vendor/payout/) and check the status shown beside your '
        'details. Shop approval and payout setup are separate steps.',
    ),
    VendorFAQ(
        'When will my vendor payout arrive?',
        ('when will my vendor payout arrive', 'payout arrival date'),
        "I can't promise a payout date from chat. Check [your payment ledger](/vendor/payments/ledger/) "
        "and your bank account. The ledger is the platform's record of what is owed, not a "
        'bank statement or proof that a transfer has landed.',
    ),
    VendorFAQ(
        'Where can I see payment transactions for my shop?',
        ('see payment transactions', 'shop payment history'),
        "Review your shop's transactions on [Payments](/vendor/payments/). That page shows "
        'transaction records and their statuses.',
    ),
    VendorFAQ(
        'What is the difference between Payments and the balance ledger?',
        ('difference between payments and ledger', 'payments versus balance ledger'),
        '[Payments](/vendor/payments/) shows transaction records. The [ledger](/vendor/payments/ledger/) '
        "shows the platform's calculation of what your shop is owed; it is not a bank statement.",
    ),
    VendorFAQ(
        'How is the platform commission applied to my sale?',
        ('how platform commission is applied', 'commission on my sale'),
        'The platform commission is applied to the goods value recorded for an order; '
        'delivery fees are excluded from the vendor commission calculation. Review your '
        'order and ledger details at [Payments](/vendor/payments/) and [Ledger](/vendor/payments/ledger/).',
    ),
    VendorFAQ(
        'Where do I check a transaction that is not marked successful?',
        ('transaction not marked successful', 'failed payment transaction'),
        'Open [Payments](/vendor/payments/) and review the transaction status and reference. '
        'If it still looks wrong, contact support with the reference from that page.',
    ),
    VendorFAQ(
        'Where do I open orders placed with my shop?',
        ('open orders placed with my shop', 'shop orders page'),
        'Open [Orders](/vendor/orders/) to review purchases for your shop. Select an order '
        'to see its details and the actions currently available.',
    ),
    VendorFAQ(
        'What does Pending mean on an order?',
        ('pending order meaning', 'order marked pending'),
        'Pending means the order has not yet moved into processing. Open it from '
        '[Orders](/vendor/orders/) and use the available action if you are ready to begin fulfilment.',
    ),
    VendorFAQ(
        'How do I start processing a customer order?',
        ('start processing a customer order', 'process a pending order'),
        'Open the order in [Orders](/vendor/orders/). A Pending order can be moved to '
        'Processing from its detail page; the app only offers valid next steps.',
    ),
    VendorFAQ(
        'How do I mark an order as shipped?',
        ('mark an order as shipped', 'ship a processing order'),
        'Open the order from [Orders](/vendor/orders/). The Ship action is available after '
        'the order is Processing; use the fields shown on that page.',
    ),
    VendorFAQ(
        'How do I mark an order as delivered?',
        ('mark an order delivered', 'confirm an order was delivered'),
        'Open the order from [Orders](/vendor/orders/). The Deliver action is available '
        'after it has been marked Shipped.',
    ),
    VendorFAQ(
        "Why can't I change an order directly to Delivered?",
        ('change order directly to delivered', 'skip order fulfilment status'),
        'Order fulfilment follows the supported sequence: Pending -> Processing -> Shipped -> '
        'Delivered. Open the order in [Orders](/vendor/orders/) and complete the next '
        'available step.',
    ),
    VendorFAQ(
        'Where do I see the delivery details for an order?',
        ('see delivery details for an order', 'buyer delivery address for my order'),
        'Open the specific order from [Orders](/vendor/orders/) to view the information '
        'needed to fulfil that purchase. Use customer details only for that order.',
    ),
    VendorFAQ(
        'Where can I see customers who bought from my shop?',
        ('customers who bought from my shop', 'my shop customer list'),
        'Open [Customers](/vendor/customers/). It lists customers connected to orders from '
        'your shop; it does not expose unrelated platform customers.',
    ),
    VendorFAQ(
        'How do I reply to a customer who messaged my shop?',
        ('reply to a customer message', 'answer a shop customer message'),
        'Open your [Messages](/vendor/messages/) inbox, select the conversation, and reply '
        "there. Keep order-specific information in the customer's own conversation.",
    ),
    VendorFAQ(
        'Where can I see sales performance and trends?',
        ('see sales performance', 'sales trends for my shop'),
        "Open [Analytics](/vendor/analytics/) for your shop's sales and order reporting.",
    ),
    VendorFAQ(
        'How do I see which products are selling best?',
        ('products selling best', 'top selling products report'),
        'Check [Analytics](/vendor/analytics/) for the product and sales reporting available '
        'for your shop.',
    ),
    VendorFAQ(
        'How do I add a product to my shop?',
        (
            'add a product to my shop', 'create a new shop product',
            'put my item up for sale', 'list a new product in my store',
        ),
        'Create a category first if needed, then choose Add product from '
        '[Products](/vendor/products/) or open [New product](/vendor/products/new/). '
        'Enter the product details, price, stock, and category, then save.',
    ),
    VendorFAQ(
        'How do I edit a product I already added?',
        ('edit a product i already added', 'change an existing shop product'),
        'Open [Products](/vendor/products/), find the item, and choose Edit. Save the '
        "changes on that product's form.",
    ),
    VendorFAQ(
        'How can I temporarily pause a product listing?',
        ('temporarily pause a product', 'pause a product listing'),
        "Use the product's Pause control in [Products](/vendor/products/). Pausing is "
        'different from deleting, so use it when you may list the item again.',
    ),
    VendorFAQ(
        'How do I permanently remove a product?',
        ('permanently remove a product', 'delete a product from my shop'),
        'Choose Delete for the item in [Products](/vendor/products/) and confirm on the '
        'confirmation page. If you only want to stop sales temporarily, pause it instead.',
    ),
    VendorFAQ(
        'Can I add several products at once?',
        ('add several products at once', 'bulk add shop products'),
        'Use [Bulk add products](/vendor/products/bulk/). Choose a category first and fill '
        'the rows you need; the bulk form supports up to 10 product rows per submission.',
    ),
    VendorFAQ(
        'How do I create a category for my products?',
        (
            'create a product category', 'add a category to my shop',
            'organize my products into categories', 'make a new shop category',
        ),
        'Open [Categories](/vendor/categories/) and choose Add category, or go directly to '
        '[New category](/vendor/categories/new/).',
    ),
    VendorFAQ(
        'Can I create multiple product categories at once?',
        ('create multiple categories at once', 'bulk add product categories'),
        'Use [Bulk categories](/vendor/categories/bulk/) and follow the form. You can also '
        'manage existing categories from [Categories](/vendor/categories/).',
    ),
    VendorFAQ(
        "How do I change a product's price?",
        ('change a product price', 'update my product price'),
        'Open [Products](/vendor/products/), choose Edit for the item, update its price, '
        'and save.',
    ),
    VendorFAQ(
        'Where do I update product stock?',
        ('update product stock', 'change inventory quantity'),
        'Edit the product from [Products](/vendor/products/) and update its stock quantity '
        'and reorder level on the product form.',
    ),
    VendorFAQ(
        'What does the reorder level do?',
        ('what does reorder level do', 'meaning of product reorder level'),
        'The reorder level is the stock threshold used for low-stock warnings. A product '
        'is considered low when its stock is at or below that value; you can adjust it by '
        'editing the product in [Products](/vendor/products/).',
    ),
    VendorFAQ(
        'Why is a product not appearing for customers?',
        ('product not appearing for customers', 'shop item missing from storefront'),
        'Check that your shop is active, the product has the correct category and stock, '
        'and its catalog visibility is not disabled. Review [Products](/vendor/products/) '
        'and [Visibility](/vendor/visibility/).',
    ),
    VendorFAQ(
        'How do I list my shop in the directory?',
        ('list my shop in the directory', 'show my shop in shop directory'),
        'Open [Visibility](/vendor/visibility/) and review the shop directory option. A '
        "shop must also meet the platform's active-status requirements before public listing.",
    ),
    VendorFAQ(
        'How do I make my products appear in the marketplace catalog?',
        ('products appear in marketplace catalog', 'list products in catalog'),
        'Open [Visibility](/vendor/visibility/) and enable the catalog option for your shop. '
        'You can review product-level catalog visibility there as well.',
    ),
    VendorFAQ(
        'How do I hide one product from the catalog but keep my shop listed?',
        ('hide one product from catalog', 'hide a product but keep shop listed'),
        'Open [Visibility](/vendor/visibility/) and use the product-level visibility controls. '
        "This lets you hide a selected item without changing the shop's overall listing.",
    ),
    VendorFAQ(
        'Where do I change my shop name and contact information?',
        ('change shop name and contact information', 'edit shop contact details'),
        'Use [Shop content](/vendor/content/) to manage the shop information and contact '
        'details available to your account.',
    ),
    VendorFAQ(
        'How do I update my shop logo or appearance?',
        ('update shop logo', 'change shop branding and appearance'),
        'Open [Shop content](/vendor/content/) and review the branding fields available '
        'for your shop, such as its logo and storefront styling.',
    ),
    VendorFAQ(
        'Can I preview my storefront before sharing it?',
        ('preview my storefront', 'preview my shop before launch'),
        'Open [Shop preview](/vendor/preview/) to check how your storefront looks.',
    ),
    VendorFAQ(
        'Where can I find my public shop link?',
        ('find my public shop link', 'copy my storefront url'),
        'Your public shop address uses `/shops/your-shop-slug/`. Find the shop link from '
        'your [Vendor Dashboard](/vendor/) and share it after the shop is active.',
    ),
    VendorFAQ(
        'Where do I write or update my shop return policy?',
        ('update shop return policy', 'write my return policy'),
        'Open [Shop content](/vendor/content/) and update the return-policy information '
        'available for your shop. For a specific disputed order, contact the customer or '
        'platform support rather than promising a refund in chat.',
    ),
    VendorFAQ(
        "Where do I set my shop's delivery base location?",
        (
            'set delivery base location', 'change my shop delivery origin',
            'where is my shop delivery starting point', 'set the location deliveries start from',
        ),
        'Open [Delivery settings](/vendor/delivery/) and select your base state, LGA, and '
        'available town or area.',
    ),
    VendorFAQ(
        'How do I choose the towns my shop delivers to?',
        ('choose towns my shop delivers to', 'select delivery towns'),
        'In [Delivery settings](/vendor/delivery/), choose the states you serve and select '
        'the towns or areas available for those states.',
    ),
    VendorFAQ(
        'How do I add another state to my delivery coverage?',
        ('add another delivery state', 'deliver to an additional state'),
        'Open [Delivery settings](/vendor/delivery/), add the state to your coverage, then '
        'choose the towns or areas you serve there and save.',
    ),
    VendorFAQ(
        'How is the delivery price for a customer calculated?',
        ('how customer delivery price is calculated', 'delivery price calculation'),
        "The quote starts from your base price and applies the destination's distance band "
        'and the applicable item-size multiplier. Check the current values in '
        '[Delivery settings](/vendor/delivery/).',
    ),
    VendorFAQ(
        'Why can the delivery price differ for two customers?',
        ('delivery price differ for customers', 'different customers delivery quote'),
        'Delivery quotes can differ because the destination state, LGA or town may fall in '
        'a different distance band, and the largest item size in the cart affects the quote. '
        'Review your bands in [Delivery settings](/vendor/delivery/).',
    ),
    VendorFAQ(
        "What happens if a customer's town is not listed?",
        ('customer town is not listed', 'town missing from delivery list'),
        'If a customer cannot select a town, checkout can use the LGA-level location when '
        'town-level precision is unavailable. Review the coverage and location settings in '
        '[Delivery settings](/vendor/delivery/).',
    ),
)


def answer_vendor_faq(message: str) -> str | None:
    """Return a vendor-specific help answer, if one matches."""
    return answer_faq(message, VENDOR_FAQS)
