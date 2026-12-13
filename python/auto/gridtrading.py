from palmmicrostock import IbkrStock

class GridTrading:
	def __init__(self, bRunning):
		self.bRunning = bRunning
		self.arOrder = {}
		if self.bRunning:
			self.arOrder['KWEB'] = self._getGridOrderArray([18.65, 19.61, 20.39, 21.56, 21.67, 21.73, 23.07, 24.63, 29.65, 30.40, 42.15], 200, 2, 6)
			self.arOrder['TLT'] = self._getGridOrderArray([77.05, 78.52, 80.45, 80.54, 80.91, 82.39, 83.31, 88.11], 100, 1, -1)
            
	@staticmethod
	def _getGridOrderArray(arPrice = [], iSize = 1, iBuyPos = -1, iSellPos = -1, iAvgPos = -1):
		iLen = len(arPrice)
		if iSellPos >= iLen or iSellPos < -1:
			iSellPos = -1
		if iBuyPos  >= iLen or iBuyPos < -1:
			iBuyPos = -1
		ar = {'price': arPrice,
			  'BUY_id': -1,
			  'SELL_id': -1,
			  'BUY_pos': iBuyPos,
			  'SELL_pos': iSellPos,
			  'BUY_org_pos': iBuyPos,
			  'SELL_org_pos': iSellPos,
			  'VWAP_pos': iAvgPos,
			  'size': iSize
			 }
		return ar

	def Run(self):
		if self.bRunning:
			for stock in IbkrStock.GetGridStock().values():
				# print(stock.GetSymbol())
				for strType in stock.GetTypeList():
					#print(stock.GetSymbolPrice(strType))
					if stock.IsUpdated(strType):
						print(stock.GetSymbol(), strType)
						stock.SetUpdated(strType, False)

	def GetSymbolArray(self):
		return self.arOrder.keys()
	